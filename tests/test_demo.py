import subprocess
import sys
import unittest

from approval_gate import Delete, Email, Payment, Principal, Review
from approval_gate.demo import _expect, preview


class DemoTests(unittest.TestCase):
    def run_demo(self, answers=None):
        cmd = [sys.executable, "-m", "approval_gate.demo"]
        if answers is not None:
            cmd.append("--interactive")
        run = subprocess.run(cmd, text=True, capture_output=True, input=answers, timeout=20)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout

    def test_comparison(self):
        output = self.run_demo()
        self.assertIn("south-mill, north-mill, north-mill", output)
        self.assertIn("one commit, one completed retry", output)
        self.assertIn("north-mill, EUR 125.00", output)
        self.assertIn("replacement survived", output)
        self.assertIn("mailbox empty after retry", output)

    def test_new_data_each_run_and_only_explicit_approval(self):
        for answers, counts in (
            ("approve\nno\napprove\n", (1, 1, 1)),
            ("yes\napprove\n\n", (0, 0, 0)),
        ):
            output = self.run_demo(answers)
            for table, count in zip(("ledger", "records", "mailbox"), counts, strict=True):
                self.assertIn(f"{table} rows | {count}", output)

    def test_eof_never_approves(self):
        output = self.run_demo("")
        self.assertIn("Stopped before deciding", output)
        self.assertNotIn("Committed locally", output)

    def test_preview_includes_complete_escaped_content(self):
        for action, expected in (
            (Payment("mill", 2**63 - 1), ["EUR 92233720368547758.07", "mill"]),
            (Delete("42", 8), ["record 42 at revision 8"]),
            (
                Email("jo@example.org", "Café", 'hello\n"approve"'),
                ["jo@example.org", r"Caf\u00e9", r"hello\n\"approve\""],
            ),
        ):
            seen = Review("req", Principal("oak", "sam"), Principal("oak", "jo"), action, 1001)
            text = preview(seen)
            for field in [*expected, "req", "oak", "sam", "jo", "01.001+00:00"]:
                self.assertIn(field, text)

    def test_experiment_rejects_duplicate_rows(self):
        with self.assertRaisesRegex(RuntimeError, "experiment mismatch"):
            _expect(["north", "north"], ["north"])
