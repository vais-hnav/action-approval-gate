"""A fictional invoice desk with separate direct and gated runs."""

import argparse
import json
import sqlite3
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from . import Blocked, Delete, Email, Gate, Payment, Principal, Review, sandbox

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


def interactive(gate: Gate, db: sqlite3.Connection) -> None:
    record = sandbox.put_record(db, "oak", "42", "Draft invoice")
    for key, action in (("invoice-71", PAYMENT), ("draft", record), ("notice", MAIL)):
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


def _expect(actual, expected) -> None:
    if actual != expected:
        raise RuntimeError(f"experiment mismatch: expected {expected!r}, observed {actual!r}")


def _attempt(gate, rid, action):
    try:
        return "committed" if gate.execute(SAM, rid, action) else "already committed"
    except Blocked as error:
        return str(error)
    except sandbox.StaleRecord:
        return "record replaced"


def _ledger(db):
    return db.execute(
        "SELECT organization,payee,eur_cents FROM ledger ORDER BY rowid"
    ).fetchall()


def experiment(gate: Gate, db: sqlite3.Connection, path: Path) -> None:
    with closing(sqlite3.connect(":memory:", autocommit=True)) as direct:
        sandbox.install(direct)
        for action in (CHANGED, PAYMENT, PAYMENT):
            sandbox.apply(direct, SAM, "invoice-71", action)
        baseline = _ledger(direct)
    north = ("oak", "north-mill", 12500)
    _expect(baseline, [("oak", "south-mill", 12500), north, north])
    print("Direct ledger | " + ", ".join(row[1] for row in baseline))

    rid = gate.propose(SAM, "invoice-71", PAYMENT)
    gate.decide(JO, gate.review(JO, rid), approve=True)
    _expect(_attempt(gate, rid, CHANGED), "action mismatch")
    _expect(_ledger(db), [])
    print("Changed payee | blocked, ledger empty")

    barrier = threading.Barrier(2, timeout=10)

    def retry(_):
        with Gate(path, handler=sandbox.apply) as worker:
            barrier.wait()
            return _attempt(worker, rid, PAYMENT)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(retry, range(2)))
    _expect(results, ["already committed", "committed"])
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--interactive", action="store_true", help="review three requests as Jo"
    )
    args = parser.parse_args()
    print("Offline simulation | temporary SQLite data only")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "desk.sqlite"
        with closing(sqlite3.connect(path, autocommit=True)) as db:
            sandbox.install(db)
            with Gate(path, handler=sandbox.apply) as gate:
                _authorize(gate)
                if args.interactive:
                    interactive(gate, db)
                else:
                    experiment(gate, db, path)


if __name__ == "__main__":
    main()
