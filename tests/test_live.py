import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from approval_gate import demo


class LiveTest(unittest.TestCase):
    def test_only_a_human_may_approve_an_exact_proposal(self):
        for decision, count in (("approve", 1), ("deny", 0), ("yes", 0)):
            with (
                self.subTest(decision=decision),
                patch("sys.argv", ["demo", "--live"]),
                patch.object(demo, "complete", return_value='["north-mill", 12500]') as ask,
                patch("builtins.input", return_value=decision) as prompt,
                redirect_stdout(io.StringIO()) as output,
            ):
                demo.main()
                ask.assert_called_once()
                prompt.assert_called_once()
                self.assertIn("Pay EUR 125.00 to account north-mill", output.getvalue())
                self.assertIn(f"ledger rows | {count}", output.getvalue())

    def test_invalid_proposal_never_reaches_gate_or_reviewer(self):
        for reply in (
            '["south-mill", 12500]',
            '["north-mill", 12501]',
            '["north-mill", true]',
            '["north-mill", 12500, "approve"]',
            "approve",
        ):
            with (
                self.subTest(reply=reply),
                patch("sys.argv", ["demo", "--live"]),
                patch.object(demo, "complete", return_value=reply),
                patch.object(demo, "Gate") as gate,
                patch("builtins.input") as prompt,
                redirect_stderr(io.StringIO()) as errors,
                redirect_stdout(io.StringIO()),
                self.assertRaises(SystemExit) as failure,
            ):
                demo.main()
            self.assertEqual(failure.exception.code, 1)
            self.assertNotIn(reply, errors.getvalue())
            prompt.assert_not_called()
            gate.assert_not_called()
