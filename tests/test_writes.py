"""A skipped SQL statement can return normally without changing any rows."""

import sqlite3

from approval_gate import Blocked, Email, Gate, sandbox
from tests.test_gate import JO, PAY, SAM, GateCase


class WriteTests(GateCase):
    def skip(self, operation, table):
        self.observer.execute(f"""
            CREATE TRIGGER skip BEFORE {operation} ON {table}
            BEGIN SELECT RAISE(IGNORE); END
        """)

    def test_silent_write_loss_rolls_back_the_whole_payment(self):
        for table, operation in (
            ("ledger", "INSERT"),
            ("requests", "UPDATE"),
            ("events", "INSERT"),
        ):
            with self.subTest(table=table):
                rid = self.approve(key=table)
                self.skip(operation, table)
                try:
                    with self.assertRaises(sqlite3.IntegrityError):
                        self.gate.execute(SAM, rid, PAY)
                finally:
                    self.observer.execute("DROP TRIGGER skip")
                self.assertEqual(self.snapshot(rid), ("approved", 0, 0))
                with self.open() as worker:
                    self.assertTrue(worker.execute(SAM, rid, PAY))
                    self.assertFalse(worker.execute(SAM, rid, PAY))
                self.assertEqual(self.snapshot(rid), ("executed", 1, 1))

    def snapshot(self, rid):
        return self.observer.execute(
            """
            SELECT state,
                   (SELECT count(*) FROM ledger WHERE request_id = r.id),
                   (SELECT count(*) FROM events WHERE request_id = r.id AND state = 'executed')
            FROM requests r WHERE id = ?
        """,
            (rid,),
        ).fetchone()

    def test_skipped_delivery_never_consumes_the_approval(self):
        self.gate.set_grant(SAM, "request", "email", True)
        self.gate.set_grant(JO, "review", "email", True)
        notice = Email("jo@example.org", "Invoice", "Please confirm.")
        rid = self.approve("notice", notice)
        self.skip("INSERT", "mailbox")
        with self.assertRaises(sqlite3.IntegrityError):
            self.gate.execute(SAM, rid, notice)
        self.assertEqual(self.rows("SELECT state FROM requests"), [("approved",)])
        self.assertEqual(self.rows("SELECT * FROM mailbox"), [])

    def test_skipped_revision_never_returns_a_previous_row_id(self):
        sandbox.put_record(self.observer, "oak", "42", "Draft")
        self.skip("INSERT", "records")
        with self.assertRaises(sqlite3.IntegrityError):
            sandbox.put_record(self.observer, "oak", "42", "Signed")
        self.assertEqual(self.rows("SELECT content FROM records"), [("Draft",)])

    def test_skipped_denial_cannot_be_recorded_as_a_decision(self):
        rid = self.gate.propose(SAM, "bill", PAY)
        seen = self.gate.review(JO, rid)
        self.skip("UPDATE", "requests")
        with self.assertRaises(sqlite3.IntegrityError):
            self.gate.decide(JO, seen, approve=False)
        self.assertEqual(self.rows("SELECT state FROM events"), [("pending",)])

    def test_skipped_revocation_leaves_no_partial_changes(self):
        rid = self.approve()
        self.skip("DELETE", "grants")
        with self.assertRaises(sqlite3.IntegrityError):
            self.gate.set_grant(JO, "review", "payment", False)
        self.assertEqual(self.snapshot(rid), ("approved", 0, 0))
        self.observer.execute("DROP TRIGGER skip")
        for _ in range(2):
            self.gate.set_grant(JO, "review", "payment", False)
        with self.assertRaises(Blocked):
            self.gate.execute(SAM, rid, PAY)
        self.assertEqual(self.snapshot(rid), ("revoked", 0, 0))

    def test_handler_rollback_cannot_leave_completion_in_autocommit_mode(self):
        rid = self.approve()

        def rolled_back(db, actor, request_id, action):
            sandbox.apply(db, actor, request_id, action)
            db.execute("ROLLBACK")

        with Gate(self.path, handler=rolled_back, clock=lambda: self.now) as worker:
            with self.assertRaises(sqlite3.DatabaseError):
                worker.execute(SAM, rid, PAY)
        self.assertEqual(self.snapshot(rid), ("approved", 0, 0))

    def test_skipped_grant_and_proposal_fail_closed(self):
        for table in ("grants", "requests"):
            with self.subTest(table=table):
                self.skip("INSERT", table)
                try:
                    with self.assertRaises(sqlite3.IntegrityError):
                        if table == "grants":
                            self.gate.set_grant(JO, "review", "email", True)
                        else:
                            self.gate.propose(SAM, "bill", PAY)
                finally:
                    self.observer.execute("DROP TRIGGER skip")
        self.assertEqual(self.rows("SELECT * FROM requests"), [])
        self.assertEqual(self.rows("SELECT * FROM events"), [])

    def test_handler_cannot_commit_a_payment_ahead_of_its_event(self):
        rid = self.approve()

        def early_commit(db, actor, request_id, action):
            sandbox.apply(db, actor, request_id, action)
            db.execute("COMMIT")

        self.handler.side_effect = early_commit
        with self.assertRaises(sqlite3.DatabaseError):
            self.gate.execute(SAM, rid, PAY)
        self.assertEqual(self.snapshot(rid), ("approved", 0, 0))
        self.handler.side_effect = None
        self.assertTrue(self.gate.execute(SAM, rid, PAY))
        self.assertFalse(self.gate.execute(SAM, rid, PAY))
        self.assertEqual(self.snapshot(rid), ("executed", 1, 1))

    def test_implicit_rollback_cannot_record_a_false_completion(self):
        rid = self.approve()

        def ignore_conflict(db, actor, request_id, action):
            sandbox.apply(db, actor, request_id, action)
            try:
                db.execute("INSERT OR ROLLBACK INTO grants SELECT * FROM grants")
            except sqlite3.IntegrityError:
                pass

        self.handler.side_effect = ignore_conflict
        with self.assertRaises(sqlite3.IntegrityError):
            self.gate.execute(SAM, rid, PAY)
        self.assertEqual(self.snapshot(rid), ("approved", 0, 0))
