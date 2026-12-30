"""A fictional invoice desk with separate direct and gated runs."""

import argparse
import json
import sqlite3
import tempfile
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from . import Action, Blocked, Delete, Email, Gate, Payment, Principal, Review, sandbox
from ._model import ModelError, complete

SAM = Principal("oak", "sam")
JO = Principal("oak", "jo")
PAYMENT = Payment("north-mill", 12500)
CHANGED = Payment("south-mill", 12500)
MAIL = Email("billing@example.org", "Invoice 71", "Please confirm receipt of invoice 71.")


def preview(review: Review) -> str:
    """Render the stored fields, including the complete escaped message body."""
    org = review.requester.organization
    until = datetime.fromtimestamp(review.expires_ms / 1000, UTC).isoformat(
        timespec="milliseconds"
    )
    lines = [
        f"Request {review.request_id} at {org}",
        f"Requested by {review.requester.user} | Reviewing as {review.reviewer.user}",
        f"Expires {until}",
    ]
    match review.action:
        case Payment(payee, cents):
            lines.append(f"Pay EUR {cents // 100}.{cents % 100:02d} to account {payee}")
        case Delete(record, revision):
            lines.append(f"Delete record {record} at revision {revision}")
        case Email(recipient, subject, body):
            lines.extend(
                [
                    f"Email to {recipient}",
                    f"Subject {json.dumps(subject)}",
                    f"Body {json.dumps(body)}",
                ]
            )
        case _:
            raise TypeError("no review format for this action")
    return "\n".join(lines)


def _authorize(gate: Gate) -> None:
    for kind in ("payment", "delete", "email"):
        gate.set_grant(SAM, "request", kind, True)
        gate.set_grant(JO, "review", kind, True)


def _proposal() -> Payment:
    raw = complete(
        "Extract a proposed payment for fictional invoice 71. Account north-mill, "
        "EUR 125.00. Return only a JSON array with two items: the account ID "
        "as a string and the amount in euro cents as an integer. No markdown.",
        allow_hosted=True,
    )
    try:
        fields = json.loads(raw)
        if not isinstance(fields, list) or len(fields) != 2:
            raise ValueError
        proposal = Payment(*fields)
    except (ValueError, TypeError, RecursionError):
        raise ModelError("Invalid payment proposal. Nothing submitted.") from None
    if proposal != PAYMENT:
        raise ModelError("Proposal differs from invoice 71. Nothing submitted.")
    return proposal


def interactive(gate: Gate, db: sqlite3.Connection, *, proposal: Payment | None = None) -> None:
    requests: list[tuple[str, Action]] = [("invoice-71", proposal or PAYMENT)]
    if proposal is None:
        record = sandbox.put_record(db, "oak", "42", "Draft invoice")
        requests.extend([("draft", record), ("notice", MAIL)])
    for key, action in requests:
        rid = gate.propose(SAM, key, action)
        seen = gate.review(JO, rid)
        print("\n" + preview(seen))
        try:
            answer = input("Type approve to execute. Any other input denies this request > ")
        except (EOFError, KeyboardInterrupt):
            print("\nStopped before deciding this request.")
            return
        try:
            gate.decide(JO, seen, approve=answer == "approve")
            gate.execute(SAM, rid, action)
        except Blocked as error:
            print(f"Stopped ({error})")
        else:
            print("Committed locally")
    for table in ("ledger", "records", "mailbox"):
        count = db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        print(f"{table} rows | {count}")


def _expect(actual: object, expected: object) -> None:
    if actual != expected:
        raise RuntimeError(f"experiment mismatch: expected {expected!r}, observed {actual!r}")


def _attempt(gate: Gate, rid: str, action: Action) -> str:
    try:
        return "committed" if gate.execute(SAM, rid, action) else "already committed"
    except Blocked as error:
        return str(error)
    except sandbox.StaleRecord:
        return "record replaced"


def _ledger(db: sqlite3.Connection) -> list[tuple[str, str, int]]:
    return db.execute(
        "SELECT organization,payee,eur_cents FROM ledger ORDER BY rowid"
    ).fetchall()


def _race(worker: Callable[[threading.Barrier], str]) -> list[str]:
    start = threading.Barrier(2, timeout=10)
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(worker, start) for _ in range(2)]
        return sorted(attempt.result() for attempt in attempts)


def _direct_run(path: Path) -> list[tuple[str, str, int]]:
    def retry(start: threading.Barrier) -> str:
        with closing(sqlite3.connect(path, autocommit=True)) as worker:
            start.wait()
            sandbox.apply(worker, SAM, "invoice-71", PAYMENT)
            return "committed"

    with closing(sqlite3.connect(path, autocommit=True)) as observer:
        sandbox.install(observer)
        with closing(sqlite3.connect(path, autocommit=True)) as worker:
            sandbox.apply(worker, SAM, "invoice-71", CHANGED)
        _expect(_race(retry), ["committed", "committed"])
        return _ledger(observer)


def experiment(gate: Gate, db: sqlite3.Connection, path: Path) -> None:
    with tempfile.TemporaryDirectory() as folder:
        baseline = _direct_run(Path(folder) / "direct.sqlite")
    north = ("oak", "north-mill", 12500)
    _expect(baseline, [("oak", "south-mill", 12500), north, north])
    print("Direct ledger | " + ", ".join(row[1] for row in baseline))

    rid = gate.propose(SAM, "invoice-71", PAYMENT)
    gate.decide(JO, gate.review(JO, rid), approve=True)
    _expect(_attempt(gate, rid, CHANGED), "action mismatch")
    _expect(_ledger(db), [])
    print("Changed payee | blocked, ledger empty")

    def retry(start: threading.Barrier) -> str:
        with Gate(path, handler=sandbox.apply) as worker:
            start.wait()
            return _attempt(worker, rid, PAYMENT)

    _expect(_race(retry), ["already committed", "committed"])
    _expect(_ledger(db), [north])
    print("Two workers   | one commit, one completed retry")
    print("Gated ledger  | north-mill, EUR 125.00")

    draft = sandbox.put_record(db, "oak", "42", "Draft invoice")
    rid = gate.propose(SAM, "draft", draft)
    gate.decide(JO, gate.review(JO, rid), approve=True)
    replacement = sandbox.put_record(db, "oak", "42", "Signed invoice")
    _expect(_attempt(gate, rid, draft), "record replaced")
    _expect(
        db.execute("SELECT * FROM records").fetchall(),
        [(replacement.revision, "oak", "42", "Signed invoice")],
    )
    print("Delete 42     | replacement survived")

    rid = gate.propose(SAM, "notice", MAIL)
    gate.decide(JO, gate.review(JO, rid), approve=False)
    for _ in range(2):
        _expect(_attempt(gate, rid, MAIL), "denied")
    _expect(db.execute("SELECT * FROM mailbox").fetchall(), [])
    print("Denied email  | mailbox empty after retry")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--interactive", action="store_true", help="review three requests as Jo")
    mode.add_argument(
        "--live", action="store_true", help="review one model-proposed fictional payment as Jo"
    )
    args = parser.parse_args()
    proposal = None
    if args.live:
        print("Model proposal for fictional invoice 71 | temporary SQLite data only")
        try:
            proposal = _proposal()
        except ModelError as error:
            parser.exit(1, f"{error}\n")
    else:
        print("Offline simulation | temporary SQLite data only")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "desk.sqlite"
        with closing(sqlite3.connect(path, autocommit=True)) as db:
            sandbox.install(db)
            with Gate(path, handler=sandbox.apply) as gate:
                _authorize(gate)
                if args.interactive or args.live:
                    interactive(gate, db, proposal=proposal)
                else:
                    experiment(gate, db, path)


if __name__ == "__main__":
    main()
