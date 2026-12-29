"""Fictional local effects. Keep these tables in the gate's database."""

import sqlite3

from .actions import Action, Delete, Email, Payment, Principal, identifier


class StaleRecord(Exception):
    """The reviewed revision no longer exists."""


def install(db: sqlite3.Connection) -> None:
    db.executescript("""
        CREATE TABLE IF NOT EXISTS ledger (
            organization TEXT, request_id TEXT, payee TEXT, eur_cents INTEGER
        );
        CREATE TABLE IF NOT EXISTS mailbox (
            organization TEXT, request_id TEXT, recipient TEXT, subject TEXT, body TEXT
        );
        CREATE TABLE IF NOT EXISTS records (
            revision INTEGER PRIMARY KEY AUTOINCREMENT,
            organization TEXT NOT NULL, record TEXT NOT NULL, content TEXT NOT NULL,
            UNIQUE (organization, record)
        );
    """)


def put_record(db: sqlite3.Connection, org: str, record: str, content: str) -> Delete:
    # REPLACE allocates a fresh revision even if the previous record was deleted.
    cursor = db.execute(
        "INSERT OR REPLACE INTO records(organization,record,content) VALUES (?,?,?)",
        (identifier(org), identifier(record), content),
    )
    return Delete(record, cursor.lastrowid)


def apply(db: sqlite3.Connection, actor: Principal, request_id: str, action: Action) -> None:
    """Run only SQL on the supplied connection. The caller owns the transaction."""
    org = actor.organization
    match action:
        case Payment(payee, cents):
            db.execute("INSERT INTO ledger VALUES (?,?,?,?)", (org, request_id, payee, cents))
        case Email(recipient, subject, body):
            db.execute(
                "INSERT INTO mailbox VALUES (?,?,?,?,?)",
                (org, request_id, recipient, subject, body),
            )
        case Delete(record, revision):
            deleted = db.execute(
                "DELETE FROM records WHERE organization=? AND record=? AND revision=?",
                (org, record, revision),
            )
            if deleted.rowcount != 1:
                raise StaleRecord("record missing or replaced")
        case _:
            raise TypeError("unknown action")
