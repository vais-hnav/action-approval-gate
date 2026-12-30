"""A durable handoff between a requester, a human reviewer and a trusted SQL handler."""

import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from os import PathLike
from typing import Self
from uuid import uuid4

from ._schema import SCHEMA, write_one
from .actions import KINDS, Action, Principal, decode, encode, identifier

type Handler = Callable[[sqlite3.Connection, Principal, str, Action], None]


class Blocked(Exception):
    """The requested operation was not permitted. No changes were committed."""


@dataclass(frozen=True, slots=True)
class Review:
    request_id: str
    requester: Principal
    reviewer: Principal
    action: Action
    expires_ms: int


def _now_ms() -> int:
    return time.time_ns() // 1_000_000


def _handler_sql(operation: int, *_: str | None) -> int:
    # Detecting an early COMMIT afterwards would leave a payment without its event.
    return sqlite3.SQLITE_DENY if operation == sqlite3.SQLITE_TRANSACTION else sqlite3.SQLITE_OK


def _identity(who: Principal) -> None:
    if type(who) is not Principal:
        raise TypeError("expected an authenticated Principal")


class Gate:
    """One connection per worker. Only trusted host code may configure the gate."""

    def __init__(
        self,
        path: str | PathLike[str],
        *,
        handler: Handler,
        ttl_seconds: int = 300,
        clock: Callable[[], int] = _now_ms,
    ):
        if type(ttl_seconds) is not int or not 1 <= ttl_seconds <= 86400:
            raise ValueError("lifetime must be 1 to 86400 seconds")
        self._ttl = ttl_seconds * 1000
        self._clock = clock
        self._handler = handler
        self._db = sqlite3.connect(path, autocommit=True)
        try:
            self._db.row_factory = sqlite3.Row
            self._db.execute("PRAGMA foreign_keys = ON")
            if self._db.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                raise RuntimeError("foreign keys unavailable")
            self._db.executescript(SCHEMA)
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _now(self) -> int:
        now = self._clock()
        if type(now) is not int or now < 0:
            raise ValueError("expected nonnegative integer milliseconds")
        return now

    @contextmanager
    def _write(self) -> Iterator[None]:
        # Take the writer lock BEFORE reading authority, request state or time.
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._db.execute("COMMIT")
        except BaseException:
            if self._db.in_transaction:
                self._db.execute("ROLLBACK")
            raise

    def _event(self, rid: str, state: str, actor: str, now: int) -> None:
        write_one(
            self._db,
            "INSERT INTO events(request_id,state,actor,at_ms) VALUES (?,?,?,?)",
            (rid, state, actor, now),
        )

    def _change(
        self, row: sqlite3.Row, state: str, actor: str, now: int, reviewer: str | None = None
    ) -> None:
        write_one(
            self._db,
            "UPDATE requests SET state=?,reviewer=coalesce(?,reviewer) WHERE id=?",
            (state, reviewer, row["id"]),
        )
        self._event(row["id"], state, actor, now)

    def set_grant(self, who: Principal, role: str, kind: str, allowed: bool) -> None:
        """Administrative operation. Withdrawal permanently invalidates live approvals."""
        _identity(who)
        if role not in ("request", "review") or kind not in KINDS or type(allowed) is not bool:
            raise ValueError("invalid grant")
        with self._write():
            params = (who.organization, who.user, role, kind)
            present = self._granted(who, role, kind)
            if allowed:
                if not present:
                    write_one(self._db, "INSERT INTO grants VALUES (?,?,?,?)", params)
                return
            if present:
                write_one(
                    self._db,
                    "DELETE FROM grants WHERE organization=? AND user=? AND role=? AND kind=?",
                    params,
                )
            column = "requester" if role == "request" else "reviewer"
            affected = self._db.execute(
                f"SELECT id FROM requests WHERE organization=? AND {column}=? "
                "AND kind=? AND state IN ('pending','approved')",
                (who.organization, who.user, kind),
            ).fetchall()
            now = self._now()
            for row in affected:
                self._change(row, "revoked", "system", now)

    def _granted(self, who: Principal, role: str, kind: str) -> bool:
        _identity(who)
        grant = self._db.execute(
            "SELECT 1 FROM grants WHERE organization=? AND user=? AND role=? AND kind=?",
            (who.organization, who.user, role, kind),
        ).fetchone()
        return grant is not None

    def _require(self, who: Principal, role: str, kind: str) -> None:
        if not self._granted(who, role, kind):
            raise Blocked("not authorized")

    def _load(self, who: Principal, rid: str) -> sqlite3.Row:
        _identity(who)
        row: sqlite3.Row | None = self._db.execute(
            "SELECT * FROM requests WHERE organization=? AND id=?",
            (who.organization, identifier(rid)),
        ).fetchone()
        if row is None:
            raise Blocked("not authorized")
        return row

    @staticmethod
    def _live(row: sqlite3.Row, now: int) -> None:
        if not row["created_ms"] <= now < row["expires_ms"]:
            raise Blocked("outside approval window")

    def require_request(self, who: Principal, kind: str) -> None:
        """Check authority before a potentially remote extraction. Propose checks again."""
        _identity(who)
        if kind not in KINDS:
            raise ValueError("unknown action kind")
        self._require(who, "request", kind)

    def propose(self, who: Principal, key: str, action: Action) -> str:
        """A retry returns the original ID without extending or reopening it."""
        kind, payload = encode(action)
        with self._write():
            self._require(who, "request", kind)
            identity = who.organization, who.user, identifier(key)
            row = self._db.execute(
                "SELECT * FROM requests WHERE organization=? AND requester=? AND retry_key=?",
                identity,
            ).fetchone()
            if row is not None:
                if (kind, payload) != (row["kind"], row["payload"]):
                    raise Blocked("retry key conflict")
                return identifier(row["id"])
            rid = uuid4().hex
            now = self._now()
            write_one(
                self._db,
                "INSERT INTO requests VALUES (?,?,?,?,?,?,?,?,'pending',NULL)",
                (rid, *identity, kind, payload, now, now + self._ttl),
            )
            self._event(rid, "pending", who.user, now)
            return rid

    def _review(self, who: Principal, row: sqlite3.Row) -> Review:
        self._require(who, "review", row["kind"])
        requester = Principal(row["organization"], row["requester"])
        if requester == who:
            raise Blocked("self-review")
        if row["state"] != "pending":
            raise Blocked("no longer pending")
        self._live(row, self._now())
        return Review(
            row["id"], requester, who, decode(row["kind"], row["payload"]), row["expires_ms"]
        )

    def review(self, who: Principal, request_id: str) -> Review:
        """Read a complete snapshot. Release the lock while the human considers it."""
        with self._write():
            return self._review(who, self._load(who, request_id))

    def decide(self, who: Principal, seen: Review, *, approve: bool) -> None:
        if type(approve) is not bool or type(seen) is not Review:
            raise ValueError("explicit review and boolean required")
        with self._write():
            row = self._load(who, seen.request_id)
            current = self._review(who, row)
            if current != seen or encode(seen.action) != (row["kind"], row["payload"]):
                raise Blocked("review mismatch")
            now = self._now()
            self._live(row, now)
            self._change(row, "approved" if approve else "denied", who.user, now, who.user)

    def withdraw(self, who: Principal, request_id: str) -> None:
        """The reviewer can withdraw their approval up to execution."""
        with self._write():
            row = self._load(who, request_id)
            if row["reviewer"] != who.user or row["state"] != "approved":
                raise Blocked("no approval to withdraw")
            self._change(row, "revoked", who.user, self._now())

    def execute(self, who: Principal, request_id: str, expected: Action) -> bool:
        """True for a new commit, False for a matching completed retry. Otherwise raise."""
        kind, payload = encode(expected)
        with self._write():
            row = self._load(who, request_id)
            if row["requester"] != who.user:
                raise Blocked("not authorized")
            self._require(who, "request", row["kind"])
            if (kind, payload) != (row["kind"], row["payload"]):
                raise Blocked("action mismatch")
            if row["state"] == "executed":
                return False
            if row["state"] != "approved":
                raise Blocked(row["state"])
            reviewer = Principal(who.organization, row["reviewer"])
            self._require(reviewer, "review", kind)
            action = decode(row["kind"], row["payload"])
            self._db.set_authorizer(_handler_sql)
            try:
                # Time can cross the deadline while permissions are being read.
                now = self._now()
                self._live(row, now)
                self._handler(self._db, who, request_id, action)
            finally:
                self._db.set_authorizer(None)
            # A constraint can still trigger an implicit rollback inside the handler.
            if not self._db.in_transaction:
                raise sqlite3.IntegrityError("handler ended the gate transaction")
            self._change(row, "executed", who.user, now)
            return True
