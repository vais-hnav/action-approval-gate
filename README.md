# Action Approval Gate

Jo approves EUR 125.00 to North Mill. A worker tries South Mill instead. Then two workers retry the original payment at the same time. Which payments reach the ledger?

This Python library binds an independent review to one exact payment, record deletion or email. Try the experiment with Python 3.12 or newer. The demo uses temporary local data and needs no accounts.

```sh
python3 -m approval_gate.demo
python3 -m approval_gate.demo --interactive
python3 -m unittest discover
```

[Original plan](PLAN.md) · [Implementation log](IMPLEMENTATION.md)
