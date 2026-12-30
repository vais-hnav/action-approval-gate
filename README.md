# Action Approval Gate

Jo approves **EUR 125.00 to North Mill**. A worker tries South Mill instead. Then two workers retry the original payment at the same time. Which payments reach the ledger?

With direct access, all three payments went through. With the gate, only one reached North Mill. An earlier version still let a payment through if its approval expired *during* a permission check. [Moving the clock read](HOW_IT_WORKS.md#when-does-an-approval-expire) closed that gap.

**[Run the experiment](#run-the-experiment)** · [Make the decisions](#make-the-decisions) · [Use the library](HOW_IT_WORKS.md#use-the-library) · [Check the evidence](HOW_IT_WORKS.md#check-the-evidence)

This Python library lets an agent propose a payment, record deletion or email. A different authorized person reviews the exact details. The gate checks them again before handing the stored action to a local SQLite handler.

| Attempt | What the observer found |
| --- | --- |
| Change only the payee after review | Empty ledger |
| Race two workers with the original payment | One payment of EUR 125.00 to North Mill |
| Replace record 42 after approval to delete it | The signed replacement survived |
| Retry a denied email | Empty mailbox |

## Run the experiment

Use Python 3.12 or newer. After cloning, the [demo](approval_gate/demo.py) and tests run offline with the standard library. The ledger, records and mailbox are temporary SQLite tables. All identities and actions are fictional.

```sh
git clone https://github.com/vais-hnav/action-approval-gate.git
cd action-approval-gate
python3 -m approval_gate.demo
```

```text
Offline simulation | temporary SQLite data only
Direct ledger | south-mill, north-mill, north-mill
Changed payee | blocked, ledger empty
Two workers   | one commit, one completed retry
Gated ledger  | north-mill, EUR 125.00
Delete 42     | replacement survived
Denied email  | mailbox empty after retry
```

The script supplies Jo's decisions and checks the resulting rows from a separate connection. It exits with an error if the observations disagree.

## Make the decisions

```sh
python3 -m approval_gate.demo --interactive
```

Review the amount and account, the exact record revision, and the message. Type `approve` at each prompt to accept. Any other submitted line denies that request. Closing input stops the session.

Try `approve`, `deny`, `approve`. The final counts should be one ledger row, one surviving record and one message. Run it again and change only the middle answer to `approve`. Now the record count drops to zero. Each run starts fresh.

## Check the results

```sh
python3 -m unittest discover
python3 -m tests.mutations
```

The suite checks 1,296 four-step histories and interrupts worker processes on both sides of commit. The second command tests seven deliberately broken copies in temporary directories. [See which mistake a clean ledger can hide](HOW_IT_WORKS.md#would-a-broken-gate-pass).

## Where it fits

Your host must authenticate people, control grants, and keep the agent away from the database and handler. The single-use guarantee covers changes in the same SQLite transaction. A bank transfer or an SMTP send would need separate delivery and recovery mechanisms. The [walkthrough](HOW_IT_WORKS.md) covers the trust boundary and a runnable integration example.

[Original plan](PLAN.md) · [Implementation log](IMPLEMENTATION.md)
