import sqlite3
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

from approval_gate import Blocked, Delete, Email, Gate, Payment, Principal, sandbox

SAM = Principal("oak", "sam")
JO = Principal("oak", "jo")
MIA = Principal("oak", "mia")
PAY = Payment("north-mill", 12500)


class GateCase(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "shop.sqlite"
        self.observer = self.enterContext(closing(sqlite3.connect(self.path, autocommit=True)))
        sandbox.install(self.observer)
        self.now = 1000000
        self.handler = Mock(wraps=sandbox.apply)
        self.gate = self.enterContext(self.open())
        self.gate.set_grant(SAM, "request", "payment", True)
        self.gate.set_grant(JO, "review", "payment", True)

    def open(self):
        return Gate(self.path, handler=self.handler, clock=lambda: self.now)

    def approve(self, key="bill", action=PAY):
        rid = self.gate.propose(SAM, key, action)
        self.gate.decide(JO, self.gate.review(JO, rid), approve=True)
        return rid

    def rows(self, query):
        return self.observer.execute(query).fetchall()


class ApprovalTests(GateCase):
    def test_only_exact_action_and_actor_reach_handler(self):
        rid = self.gate.propose(SAM, "bill", PAY)
        with self.assertRaisesRegex(Blocked, "pending"):
            self.gate.execute(SAM, rid, PAY)
        review = self.gate.review(JO, rid)
        self.assertEqual((review.action, review.requester, review.reviewer), (PAY, SAM, JO))
        self.gate.decide(JO, review, approve=True)
        self.gate.set_grant(MIA, "request", "payment", True)
        with self.assertRaises(Blocked):
            self.gate.execute(MIA, rid, PAY)
        for action in (
            Payment("south-mill", 12500),
            Payment("north-mill", 12501),
            Delete("north-mill", 12500),
            Email("a@example.org", "A", "B"),
        ):
            with self.assertRaisesRegex(Blocked, "mismatch"):
                self.gate.execute(SAM, rid, action)
        self.handler.assert_not_called()
        self.assertEqual(self.rows("SELECT * FROM ledger"), [])
        self.assertTrue(self.gate.execute(SAM, rid, PAY))
        with self.open() as worker:
            self.assertFalse(worker.execute(SAM, rid, PAY))
        self.handler.assert_called_once()
        self.assertEqual(self.handler.call_args.args[1:], (SAM, rid, PAY))
        self.assertIsNot(self.handler.call_args.args[-1], PAY)
        self.assertEqual(self.rows("SELECT * FROM ledger"), [("oak", rid, "north-mill", 12500)])
        self.assertEqual(
            self.rows("SELECT state,actor FROM events ORDER BY sequence"),
            [("pending", "sam"), ("approved", "jo"), ("executed", "sam")],
        )

    def test_retry_key_is_scoped_and_never_renews_a_request(self):
        rid = self.approve()
        self.now += 300000
        self.assertEqual(self.gate.propose(SAM, "bill", PAY), rid)
        with self.assertRaisesRegex(Blocked, "conflict"):
            self.gate.propose(SAM, "bill", Payment("south", 1))
        with self.assertRaisesRegex(Blocked, "window"):
            self.gate.execute(SAM, rid, PAY)
        for actor in (MIA, Principal("elm", "sam")):
            self.gate.set_grant(actor, "request", "payment", True)
            self.assertNotEqual(self.gate.propose(actor, "bill", PAY), rid)

    def test_independent_reviewer_and_organization(self):
        with self.assertRaises(Blocked):
            self.gate.propose(JO, "bill", PAY)
        rid = self.gate.propose(SAM, "bill", PAY)
        self.gate.set_grant(SAM, "review", "payment", True)
        with self.assertRaisesRegex(Blocked, "self-review"):
            self.gate.review(SAM, rid)
        elsewhere = Principal("elm", "jo")
        self.gate.set_grant(elsewhere, "review", "payment", True)
        self.gate.set_grant(MIA, "review", "email", True)
        for actor in (elsewhere, MIA):
            with self.assertRaises(Blocked):
                self.gate.review(actor, rid)
        self.gate.decide(JO, self.gate.review(JO, rid), approve=True)
        other = Principal("elm", "sam")
        self.gate.set_grant(other, "request", "payment", True)
        with self.assertRaises(Blocked):
            self.gate.execute(other, rid, PAY)
        self.handler.assert_not_called()

    def test_denial_is_terminal_and_a_second_reviewer_cannot_overwrite_it(self):
        self.gate.set_grant(MIA, "review", "payment", True)
        rid = self.gate.propose(SAM, "bill", PAY)
        seen = self.gate.review(JO, rid)
        alternative = self.gate.review(MIA, rid)
        with self.assertRaisesRegex(Blocked, "mismatch"):
            self.gate.decide(MIA, seen, approve=True)
        with self.assertRaisesRegex(Blocked, "mismatch"):
            self.gate.decide(JO, replace(seen, action=Payment("other", 1)), approve=True)
        with self.assertRaises(ValueError):
            self.gate.decide(JO, seen, approve="yes")
        self.gate.decide(JO, seen, approve=False)
        with self.assertRaisesRegex(Blocked, "pending"):
            self.gate.decide(MIA, alternative, approve=True)
        with self.assertRaisesRegex(Blocked, "denied"):
            self.gate.execute(SAM, rid, PAY)
        self.handler.assert_not_called()

    def test_expiry_at_decision_and_execution(self):
        before = self.approve("before")
        at = self.approve("at")
        pending = self.gate.propose(SAM, "waiting", PAY)
        seen = self.gate.review(JO, pending)
        self.now = seen.expires_ms - 1
        self.assertTrue(self.gate.execute(SAM, before, PAY))
        self.now += 1
        with self.assertRaisesRegex(Blocked, "window"):
            self.gate.decide(JO, seen, approve=True)
        with self.assertRaisesRegex(Blocked, "window"):
            self.gate.execute(SAM, at, PAY)
        self.handler.assert_called_once()

    def test_revocation_survives_regrant_and_is_action_specific(self):
        with self.open() as admin:
            for actor, role in ((SAM, "request"), (JO, "review")):
                rid = self.approve(role)
                admin.set_grant(actor, role, "payment", False)
                admin.set_grant(actor, role, "payment", True)
                with self.assertRaisesRegex(Blocked, "revoked"):
                    self.gate.execute(SAM, rid, PAY)
            self.handler.assert_not_called()
            live = self.approve("other")
            admin.set_grant(JO, "review", "email", False)
            self.assertTrue(self.gate.execute(SAM, live, PAY))

    def test_reviewer_can_withdraw_until_execution(self):
        rid = self.approve()
        with self.assertRaises(Blocked):
            self.gate.withdraw(SAM, rid)
        self.gate.withdraw(JO, rid)
        with self.assertRaisesRegex(Blocked, "revoked"):
            self.gate.execute(SAM, rid, PAY)
        other = self.approve("another")
        self.gate.execute(SAM, other, PAY)
        with self.assertRaises(Blocked):
            self.gate.withdraw(JO, other)

    def test_review_cannot_survive_requester_revocation(self):
        rid = self.gate.propose(SAM, "pending", PAY)
        seen = self.gate.review(JO, rid)
        self.gate.set_grant(SAM, "request", "payment", False)
        self.gate.set_grant(SAM, "request", "payment", True)
        with self.assertRaises(Blocked):
            self.gate.decide(JO, seen, approve=True)

    def test_immutable_details_and_fail_closed_when_final_audit_write_fails(self):
        rid = self.approve()
        with self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
            self.observer.execute("UPDATE requests SET payload='{}'")
        self.observer.execute("""
            CREATE TRIGGER interrupt BEFORE INSERT ON events WHEN NEW.state='executed'
            BEGIN SELECT RAISE(ABORT, 'audit unavailable'); END
        """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "audit unavailable"):
            self.gate.execute(SAM, rid, PAY)
        self.handler.assert_called_once()
        self.assertEqual(self.rows("SELECT * FROM ledger"), [])
        self.assertEqual(self.rows("SELECT state FROM requests"), [("approved",)])
        self.observer.execute("DROP TRIGGER interrupt")
        self.assertTrue(self.gate.execute(SAM, rid, PAY))
        self.assertEqual(self.rows("SELECT count(*) FROM ledger"), [(1,)])

    def test_concurrent_retries(self):
        rid = self.approve()
        barrier = threading.Barrier(8, timeout=10)

        def run(_):
            with self.open() as worker:
                barrier.wait()
                return worker.execute(SAM, rid, PAY)

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertCountEqual(pool.map(run, range(8)), [True] + [False] * 7)
        self.handler.assert_called_once()
        self.assertEqual(self.rows("SELECT count(*) FROM ledger"), [(1,)])

    def test_strict_host_inputs(self):
        for bad in (1, "false", None):
            with self.assertRaises(ValueError):
                self.gate.set_grant(SAM, "request", "payment", bad)
        with self.assertRaises(TypeError):
            self.gate.propose({"user": "sam"}, "bill", PAY)
        with self.assertRaises(ValueError):
            Gate(self.path, handler=self.handler, ttl_seconds=True)
        self.assertEqual(self.rows("SELECT * FROM requests"), [])
