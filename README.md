# Action Approval Gate

Invoice 71 is for **EUR 125.00 to North Mill**. Jo approves it. A worker changes the payee to South Mill, then two workers retry the original payment at the same time.

With direct access to the ledger, the workers paid out EUR 375.00. With the gate, North Mill got EUR 125.00 once. You can run both cases locally with fictional accounts.

**[Run the experiment](#run-the-experiment)** · [Make the decisions](#make-the-decisions) · [Use the library](HOW_IT_WORKS.md#use-the-library) · [Check the evidence](HOW_IT_WORKS.md#check-the-evidence)

Action Approval Gate is a Python library for workflows where a second person must approve a payment, deletion or email. The reviewer sees the exact details. When a worker asks to execute, the gate checks that the request still matches and the approval is still valid. It commits the local change and marks the approval used in one SQLite transaction.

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

The script plays Jo's part. Both runs use a fresh database and the same two-worker race. A separate connection reads the resulting rows. A wrong payee, a duplicate payment or a missing replacement makes the demo fail.

## Make the decisions

```sh
python3 -m approval_gate.demo --interactive
```

Review the amount and account, the exact record revision, and the message. Type `approve` at each prompt to accept. Any other submitted line denies that request. Closing input stops the session.

Enter `approve`, `deny`, `approve`. You should see one payment, one surviving draft and one message. Run it again and approve all three. Only the record count changes, from one to zero. In this version of the exercise nobody replaces the draft while you review it.

## Check the results

```sh
python3 -m unittest discover
python3 -m tests.mutations
```

The suite checks 1,296 sequences of decisions and retries. It also stops a worker just before and just after commit. The second command runs seven deliberately broken copies of the gate in temporary directories. [One of them leaves the ledger looking exactly right](HOW_IT_WORKS.md#would-a-broken-gate-pass).

Two bugs turned up only when we changed what happened partway through a transaction. An approval could [expire during a permission check](HOW_IT_WORKS.md#when-does-an-approval-expire), and SQLite could [skip a write without raising an error](HOW_IT_WORKS.md#what-if-a-write-is-skipped). The walkthrough shows how to reproduce both.

## Where it fits

Your host must authenticate people, control grants, and keep the agent away from the database and handler. The single-use guarantee covers changes in the same SQLite transaction. A bank transfer or an SMTP send would need separate delivery and recovery mechanisms. The [walkthrough](HOW_IT_WORKS.md) covers the trust boundary and a runnable integration example.

[Original plan](PLAN.md) · [Implementation log](IMPLEMENTATION.md)
