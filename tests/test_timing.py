"""Advance a controlled clock during real SQLite lookups, with no scheduler sleeps."""

from approval_gate import Blocked
from tests.test_gate import JO, PAY, SAM, GateCase


class TimingTests(GateCase):
    def measure(self, offset):
        rid = self.gate.propose(SAM, f"bill-{offset}", PAY)
        review = self.gate.review(JO, rid)
        self.gate.decide(JO, review, approve=True)
        self.now = review.expires_ms - 2
        reached = []

        def advance(sql):
            if "FROM grants" in sql and "'review'" in sql:
                reached.append(sql)
                self.now = review.expires_ms + offset

        self.gate._db.set_trace_callback(advance)
        try:
            try:
                self.gate.execute(SAM, rid, PAY)
            except Blocked as error:
                self.assertEqual(str(error), "outside approval window")
        finally:
            self.gate._db.set_trace_callback(None)
        self.assertEqual(len(reached), 1)
        return (
            sum(call.args[2] == rid for call in self.handler.call_args_list),
            self.observer.execute(
                "SELECT count(*) FROM ledger WHERE request_id=?", (rid,)
            ).fetchone()[0],
        )

    def test_expiry_during_reviewer_lookup(self):
        for offset in (-1, 0, 1):
            with self.subTest(offset=offset):
                self.assertEqual(self.measure(offset), (1, 1) if offset < 0 else (0, 0))

    def test_expiry_during_decision(self):
        rid = self.gate.propose(SAM, "bill", PAY)
        seen = self.gate.review(JO, rid)
        self.now = seen.expires_ms - 1

        def advance(sql):
            if "FROM grants" in sql:
                self.now = seen.expires_ms

        self.gate._db.set_trace_callback(advance)
        with self.assertRaisesRegex(Blocked, "window"):
            self.gate.decide(JO, seen, approve=True)
        self.assertEqual(self.rows("SELECT state FROM requests"), [("pending",)])

    def test_deadline_is_for_admission_not_commit(self):
        from approval_gate import sandbox

        rid = self.approve()

        def during_effect(*args):
            self.now += 300000
            sandbox.apply(*args)

        self.handler.side_effect = during_effect
        self.assertTrue(self.gate.execute(SAM, rid, PAY))
        self.assertFalse(self.gate.execute(SAM, rid, PAY))
        self.assertEqual(self.rows("SELECT count(*) FROM ledger"), [(1,)])
