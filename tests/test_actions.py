import sqlite3
import unittest
from contextlib import closing

from approval_gate import Delete, Email, Payment, Principal, sandbox
from approval_gate.actions import decode, encode

SAM = Principal("oak", "sam")


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:", autocommit=True)))
        sandbox.install(self.db)

    def test_direct_writes_allow_substitution_and_replay(self):
        intended = Payment("north-mill", 12500)
        for action in (Payment("south-mill", 12500), intended, intended):
            sandbox.apply(self.db, SAM, "invoice-71", action)
        self.assertEqual(
            self.db.execute("SELECT payee,eur_cents FROM ledger ORDER BY rowid").fetchall(),
            [("south-mill", 12500), ("north-mill", 12500), ("north-mill", 12500)],
        )

    def test_direct_delivery(self):
        mail = Email("jo@example.org", "Invoice", "First line\nSecond line")
        sandbox.apply(self.db, SAM, "notice", mail)
        self.assertEqual(
            self.db.execute("SELECT * FROM mailbox").fetchall(),
            [("oak", "notice", "jo@example.org", "Invoice", "First line\nSecond line")],
        )

    def test_record_id_reuse_does_not_restore_revision(self):
        first = sandbox.put_record(self.db, "oak", "42", "Draft")
        other = sandbox.put_record(self.db, "elm", "42", "Private")
        with self.assertRaises(sandbox.StaleRecord):
            sandbox.apply(self.db, SAM, "delete", other)
        sandbox.apply(self.db, SAM, "delete", first)
        second = sandbox.put_record(self.db, "oak", "42", "Approved")
        third = sandbox.put_record(self.db, "oak", "42", "Replacement")
        self.assertLess(first.revision, second.revision)
        self.assertLess(second.revision, third.revision)
        for stale in (first, second):
            with self.assertRaises(sandbox.StaleRecord):
                sandbox.apply(self.db, SAM, "delete", stale)
        self.assertCountEqual(
            self.db.execute("SELECT content FROM records").fetchall(),
            [("Private",), ("Replacement",)],
        )


class InputTests(unittest.TestCase):
    def test_strict_ids_and_numbers(self):
        for invalid in (False, True, 0, -1, 1.0, "1", 2**63, None):
            for cls in (Payment, Delete):
                with self.subTest(cls=cls, value=invalid), self.assertRaises(ValueError):
                    cls("id", invalid)
        for invalid in ("", "a\n", "a b", "a" * 65, None, 2):
            with self.assertRaises(ValueError):
                Principal("oak", invalid)
        with self.assertRaises(TypeError):
            encode({"kind": "delete", "record": "42"})

    def test_message_display_boundaries(self):
        for args in (
            ("jo@example.org\ncc:a", "hello", "text"),
            ("jo@example.org", "hello\nthere", "text"),
            ("jo@example.org", "hi", "\x1b[2J"),
            ("jo@example.org", "hi", "hidden\u202e"),
            ("jo@example.org", "hi", "a" * 4097),
            ("jo@example.org", "hi", " "),
        ):
            with self.assertRaises(ValueError):
                Email(*args)

    def test_action_round_trip_and_noncanonical_storage(self):
        for action in (
            Payment("north", 2**63 - 1),
            Delete("42", 1),
            Email("a@example.org", "Café", "Line\nTwo"),
        ):
            self.assertEqual(decode(*encode(action)), action)
        with self.assertRaises(ValueError):
            decode("payment", '{"payee":"A","payee":"B","eur_cents":1}')
