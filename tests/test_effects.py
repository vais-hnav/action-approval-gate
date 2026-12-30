"""Check the handler boundary even when a premature call could leave no rows."""

import sqlite3
from itertools import product

from approval_gate import Blocked, Delete, Email, Payment, Principal, sandbox
from tests.test_gate import JO, PAY, SAM, GateCase


class EffectTests(GateCase):
    def test_exact_email_and_revision(self):
        for kind in ("email", "delete"):
            self.gate.set_grant(SAM, "request", kind, True)
            self.gate.set_grant(JO, "review", kind, True)
        mail = Email("jo@example.org", "Invoice", "Line one\nLine two")
        rid = self.approve("notice", mail)
        for changed in (
            Email("mia@example.org", mail.subject, mail.body),
            Email(mail.recipient, "Reminder", mail.body),
            Email(mail.recipient, mail.subject, mail.body + "."),
        ):
            with self.assertRaisesRegex(Blocked, "action mismatch"):
                self.gate.execute(SAM, rid, changed)
        self.handler.assert_not_called()
        self.assertTrue(self.gate.execute(SAM, rid, mail))
        self.assertFalse(self.gate.execute(SAM, rid, mail))
        self.assertEqual(
            self.rows("SELECT * FROM mailbox"),
            [("oak", rid, "jo@example.org", "Invoice", "Line one\nLine two")],
        )

        old = sandbox.put_record(self.observer, "oak", "42", "Draft")
        delete = self.approve("draft", old)
        new = sandbox.put_record(self.observer, "oak", "42", "Signed")
        self.handler.reset_mock()
        for changed in (new, Delete("43", old.revision)):
            with self.assertRaises(Blocked):
                self.gate.execute(SAM, delete, changed)
        self.handler.assert_not_called()
        with self.assertRaises(sandbox.StaleRecord):
            self.gate.execute(SAM, delete, old)
        self.handler.assert_called_once()
        self.assertEqual(self.rows("SELECT content FROM records"), [("Signed",)])
        fresh = self.approve("signed", new)
        self.assertTrue(self.gate.execute(SAM, fresh, new))
        self.assertEqual(self.rows("SELECT * FROM records"), [])

    def test_live_grants_even_when_invalidation_is_missing(self):
        # Fault injection. Bypass administrative invalidation in this disposable database
        # to observe the independent permission checks at the last possible moment.
        for request, review in product((False, True), repeat=2):
            with self.subTest(request=request, review=review):
                self.gate.set_grant(SAM, "request", "payment", True)
                self.gate.set_grant(JO, "review", "payment", True)
                rid = self.approve(f"pair-{int(request)}-{int(review)}")
                self.handler.reset_mock()
                for present, role in ((request, "request"), (review, "review")):
                    if not present:
                        self.observer.execute("DELETE FROM grants WHERE role=?", (role,))
                if request and review:
                    self.assertTrue(self.gate.execute(SAM, rid, PAY))
                    self.handler.assert_called_once()
                else:
                    with self.assertRaisesRegex(Blocked, "not authorized"):
                        self.gate.execute(SAM, rid, PAY)
                    self.handler.assert_not_called()

    def test_swapping_payee_never_dispatches_even_the_original(self):
        rid = self.approve()
        try:
            self.gate.execute(SAM, rid, Payment("south-mill", 12500))
        except Blocked:
            pass
        self.assertEqual(self.handler.call_count, 0)
        self.assertEqual(self.rows("SELECT * FROM ledger"), [])

    def test_other_organization_has_no_effect_with_matching_names_and_grants(self):
        rid = self.approve()
        other = Principal("elm", "sam")
        self.gate.set_grant(other, "request", "payment", True)
        self.gate.set_grant(Principal("elm", "jo"), "review", "payment", True)
        try:
            self.gate.execute(other, rid, PAY)
        except Blocked:
            pass
        self.assertEqual(self.handler.call_count, 0)
        self.assertEqual(self.rows("SELECT * FROM ledger"), [])

    def test_pending_call_cannot_hide_behind_rollback(self):
        rid = self.gate.propose(SAM, "bill", PAY)
        try:
            self.gate.execute(SAM, rid, PAY)
        except Blocked:
            pass
        self.assertEqual(self.rows("SELECT * FROM ledger"), [])
        self.assertEqual(self.handler.call_count, 0)

    def test_lock_failure_does_not_dispatch(self):
        rid = self.approve()
        self.gate._db.execute("PRAGMA busy_timeout = 0")
        self.observer.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaises(sqlite3.OperationalError) as caught:
                self.gate.execute(SAM, rid, PAY)
            self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
            self.handler.assert_not_called()
        finally:
            self.observer.execute("ROLLBACK")
        self.assertTrue(self.gate.execute(SAM, rid, PAY))
