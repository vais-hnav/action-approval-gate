# Action Approval Gate

## Submit a real proposal for separate review

Copy [`.env.example`](.env.example) to `.env` if you don't have one yet. Set `GEMINI_API_KEY` for `AI_MODEL=gemini/gemini-3.5-flash-lite`. To test the connection with fictional data, run `python3 -m approval_gate.demo --live` in this checkout.

Use Python 3.12+ and a [host-provisioned gate](HOW_IT_WORKS.md#use-the-library) with existing requester and reviewer grants. These commands are for trusted operators. Your application must supply authenticated identities and protect database access.

```sh
python3 -m approval_gate propose --db actions.sqlite --org oak --user sam \
  --key invoice-71 --kind payment --allow-hosted < local/instruction.txt
python3 -m approval_gate review --db actions.sqlite --org oak --user jo REQUEST_ID
```

The first command sends the instruction and expected field format to the model. The host validates a payment, deletion or email and stores a pending proposal. Use the returned request ID in the second command. A separate reviewer checks every field against the original request and types `approve` or `deny` at a local terminal. The review command records a decision. Only your application's trusted handler can execute an approved action.

In Python, call `approval_gate.propose_from_text(gate, principal, retry_key, kind, instruction, allow_hosted=True)`. Use a stable retry key for the same intent. A repeat can make another model call. The gate rejects conflicting payloads for a reused key. Model extraction can be inaccurate even when the fields pass validation.

**Model settings.** Keep the key in the ignored `.env` or the shell. Installed packages use the shell. Use `ollama/MODEL_TAG`, `openai/MODEL_ID` or `custom/MODEL_ID` with the matching settings for other providers. Legacy `DEMO_MODEL` settings still work. Omit `--allow-hosted` for a trusted loopback server. Use only a local server that does not forward data. Hosted requests may incur charges.

## Try the fictional example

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

## Review a model proposal

```sh
python3 -m approval_gate.demo --live
```

One request asks the model to extract a payee and amount from fictional invoice 71. A malformed or mismatched proposal stops before review. Check the stored payment as Jo. Only typing `approve` commits it to the temporary local ledger. Any other submitted line denies it. The model never receives your decision.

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
