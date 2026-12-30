import unittest
from unittest.mock import Mock, patch

from approval_gate import (
    Blocked,
    Delete,
    Email,
    Gate,
    ModelError,
    Payment,
    Principal,
    extract_action,
    propose_from_text,
)


class Proposals(unittest.TestCase):
    def setUp(self):
        self.effect = Mock()
        self.gate = self.enterContext(Gate(":memory:", handler=self.effect))
        self.requester = Principal("company", "worker")
        self.reviewer = Principal("company", "manager")
        self.ask = self.enterContext(patch("approval_gate.proposals.complete"))
        self.ask.return_value = '["recipient", 2450]'

    def test_validate_action_field_types_and_shape(self):
        for kind, raw, expected in (
            ("delete", '["draft", 8]', Delete("draft", 8)),
            ("payment", '["vendor", 50]', Payment("vendor", 50)),
            ("email", '["a@b.org","Subject","Body"]', Email("a@b.org", "Subject", "Body")),
        ):
            self.ask.return_value = raw
            self.assertEqual(extract_action(kind, "instruction"), expected)
        for reply in ('["vendor",true]', '["vendor",123,"approve"]', "[]", "approve"):
            self.ask.return_value = reply
            with self.assertRaises(ModelError):
                extract_action("payment", "text")

    def test_both_grants_and_separate_human_decision(self):
        def submit():
            return propose_from_text(
                self.gate,
                self.requester,
                "invoice",
                "payment",
                "pay 24.50",
                allow_hosted=True,
            )

        with self.assertRaises(Blocked):
            submit()
        self.ask.assert_not_called()
        self.gate.set_grant(self.requester, "request", "payment", True)
        self.gate.set_grant(self.reviewer, "review", "payment", True)
        rid = submit()
        self.assertEqual(submit(), rid)
        review = self.gate.review(self.reviewer, rid)
        self.assertEqual(review.action, Payment("recipient", 2450))
        with self.assertRaises(Blocked):
            self.gate.execute(self.requester, rid, review.action)
        self.effect.assert_not_called()
        self.gate.decide(self.reviewer, review, approve=True)
        self.assertTrue(self.gate.execute(self.requester, rid, review.action))
        self.effect.assert_called_once()

    def test_revoke_request_permission_during_model_call(self):
        self.gate.set_grant(self.requester, "request", "payment", True)

        def revoke(*args, **kwargs):
            self.gate.set_grant(self.requester, "request", "payment", False)
            return '["recipient", 2450]'

        self.ask.side_effect = revoke
        with self.assertRaises(Blocked):
            propose_from_text(self.gate, self.requester, "id", "payment", "pay")
        self.effect.assert_not_called()
