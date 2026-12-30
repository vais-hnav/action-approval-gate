# Implementation log

[Original question](PLAN.md) · [Planning commit](https://github.com/vais-hnav/action-approval-gate/commit/8f53764adbb8239f4f6c9e4239c94cc08c9afeda)

Each test count below is for the full suite at that point, run separately with Python 3.12 and 3.13.

## 1. Give the worker direct access

The [sandbox](approval_gate/sandbox.py) has no uniqueness constraint on the ledger's request ID. That makes duplicate calls visible. With one invoice key, [the direct test](tests/test_actions.py) recorded EUR 125.00 to South Mill and two more payments of EUR 125.00 to North Mill. It also checked the mailbox contents and confirmed that replacing record 42 allocates a different revision.

[Phase 1](https://github.com/vais-hnav/action-approval-gate/commit/a235b9524e64becc334dd1eb875c43362ae771a6) · 6 tests passed on each version. Ruff lint and formatting passed.
