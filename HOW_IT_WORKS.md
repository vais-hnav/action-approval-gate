# How Action Approval Gate works

[Run the experiment](README.md#run-the-experiment) · [Original plan](PLAN.md) · [Implementation log](IMPLEMENTATION.md)

Sam's workflow has permission to request payments. Jo has permission to review them. Neither permission answers the question the worker faces on a retry. Did the first attempt actually pay the invoice?

Suppose a worker loses the reply after paying the [demo invoice](approval_gate/demo.py). It can safely ask again with the same request ID and details. The gate finds the completed request and returns `False`. That means the payment already went through. A refusal raises `Blocked` instead.

## Follow one invoice

```mermaid
sequenceDiagram
    participant S as Sam's workflow
    participant G as Gate
    participant J as Jo's review terminal
    participant D as SQLite
    S->>G: Propose EUR 125.00 to North Mill
    G->>D: Store pending request and event
    G-->>S: Request ID
    J->>G: Review the request
    G-->>J: Requester, exact action, deadline and ID
    J->>G: Approve this snapshot
    G->>D: Check snapshot and commit approval
    S->>G: Execute with South Mill
    G->>D: Read the stored request under a writer lock
    G-->>S: Mismatch, transaction rolled back
    S->>G: Execute with North Mill
    G->>D: Begin immediate, check request and both grants
    G->>G: Decode stored action and check time
    G->>D: Insert payment, mark executed, record event
    G->>D: Commit
    G-->>S: True
    S->>G: Retry the same payment
    G->>D: Read completed request
    G-->>S: False, no new payment
```

### What gets approved

The host constructs a [Principal](approval_gate/actions.py) from a trusted organization and user ID. The requester needs a `request` grant for that action kind. A different user in the same organization needs a matching `review` grant. A person with both roles still cannot review their own request. IDs are case-sensitive. Use one stable ID per identity.

The host passes typed actions. The gate rejects unknown types, records the kind separately and encodes the fields as sorted, compact JSON. The [schema](approval_gate/_schema.py) prevents ordinary updates to the stored intent. This avoids trusting an editable summary or an agent-supplied confirmation flag.

| Action | Bound fields | Why they matter |
| --- | --- | --- |
| `Payment("north-mill", 12500)` | Payee account and positive integer EUR cents | An exact integer rules out fractional cents, booleans and floating-point rounding. The source is the organization's fictional account. |
| `Delete("42", 1)` | Record ID and revision | A replacement with the same ID has a different revision. |
| `Email("jo@example.org", "Invoice", "Received")` | One recipient, subject and full plain-text body | Changing one character requires another review. The address format is deliberately limited. |

The [preview](approval_gate/demo.py) formats cents using integer arithmetic, escapes message text and shows the requester, reviewer, organization, ID and UTC deadline. It displays the stored fields, including the whole body. Line breaks in a body appear as escaped characters. Nothing holds the database lock while the human decides.

A retry key identifies a proposal within one organization and requester. The same key and payload return the original request ID, even after denial or expiry. Different details under that key raise `Blocked`. A genuinely new action needs a new key and its own review. Two separate approvals for the same invoice can therefore produce two payments. The host should choose stable business keys and keep the request history.

### Which transitions are possible

| Starting state | Operation | Result |
| --- | --- | --- |
| Pending | Reviewer accepts or denies the matching snapshot | Approved or denied |
| Pending | Requester's grant removed | Revoked |
| Approved | Original reviewer withdraws or either relevant grant is removed | Revoked |
| Approved | Authorized execution and handler succeed | Executed |
| Approved | Handler or final event write raises before commit | Transaction rolls back to approved |
| Executed | Same authorized requester retries identical details | Returns `False` without another call |

Denied, revoked and executed requests never reopen through the API. Restoring a grant does not restore an invalidated request. The gate checks the clock when someone tries to use an approval. An expired row can still say `approved`, but the gate will refuse to run it. A completed retry still reports completion after the deadline if the requester remains authorized.

### Where a second worker stops

[Gate.execute](approval_gate/gate.py) takes a [SQLite writer lock](https://www.sqlite.org/lang_transaction.html) with `BEGIN IMMEDIATE`. The [Python connection](https://docs.python.org/3.12/library/sqlite3.html#transaction-control-via-the-autocommit-attribute) uses SQLite autocommit mode so the gate can issue explicit transaction statements.

1. Load by organization and request ID. Check the original requester and their live permission.
2. Compare the entire expected action with the stored kind and fields. Stop on mismatch, even if an earlier worker succeeded.
3. Return `False` for an identical completed retry. Otherwise require approval and the reviewer's current permission.
4. Decode the stored action, read the clock and check the approval window. Pass that stored action to the handler.
5. Update the request and insert the execution event. Commit all three changes and return `True`.

SQLite serializes writers. A competing worker sees the first worker's commit or rollback when it acquires the lock. A lock timeout raises a database error. There is no direct-access fallback. The [concurrency test](tests/test_gate.py) starts eight workers with separate connections. One handler ran, one payment committed and seven workers got `False`.

A withdrawal that commits first prevents dispatch. The [overlap test](tests/test_recovery.py) stops a worker after its insert and starts a withdrawal on another connection. An observer still sees an approved request and an empty ledger. Once the first worker commits, the withdrawal fails. It cannot recall the payment.

### Why record 42 survives

The [sandbox](approval_gate/sandbox.py) allocates a fresh [SQLite revision](https://www.sqlite.org/autoinc.html) for every committed replacement. A request to change the reviewed revision fails at the gate. If the original request is unchanged but the record has moved on, the handler attempts a conditional deletion using organization, ID and revision together. Zero affected rows raise `StaleRecord` and the transaction rolls back. The original request retains its approval until it expires or is withdrawn. The new revision needs its own request.

A host must obtain revisions from committed records and change them on every replacement. The gate checks the supplied identity of the target. It cannot tell whether a reviewer inspected the underlying record.

## Use the library

In a virtual environment, run `python3 -m pip install .` from the checkout. The package has no runtime dependencies. The example below also runs directly from the repository root. It scripts the review for reproducibility. Use the [interactive example](approval_gate/demo.py) to see where a person makes that choice.

```python
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from approval_gate import Blocked, Gate, Payment, Principal, sandbox

sam, jo = Principal("oak", "sam"), Principal("oak", "jo")
payment = Payment("north-mill", 12500)

with TemporaryDirectory() as folder:
    path = Path(folder) / "desk.sqlite"
    with closing(sqlite3.connect(path, autocommit=True)) as observer:
        sandbox.install(observer)
        with Gate(path, handler=sandbox.apply) as gate:
            gate.set_grant(sam, "request", "payment", True)
            gate.set_grant(jo, "review", "payment", True)
            rid = gate.propose(sam, "invoice-71", payment)
            seen = gate.review(jo, rid)
            print(seen.action)
            gate.decide(jo, seen, approve=True)
            try:
                gate.execute(sam, rid, Payment("south-mill", 12500))
            except Blocked as error:
                print(error)
            print(gate.execute(sam, rid, payment))
            print(gate.execute(sam, rid, payment))
        print(observer.execute("SELECT payee, eur_cents FROM ledger").fetchall())
        print(observer.execute("SELECT state, actor FROM events ORDER BY sequence").fetchall())
```

```text
Payment(payee='north-mill', eur_cents=12500)
action mismatch
True
False
[('north-mill', 12500)]
[('pending', 'sam'), ('approved', 'jo'), ('executed', 'sam')]
```

Try inserting `gate.withdraw(jo, rid)` immediately after the decision. The original payment now raises `Blocked` with reason `revoked`. No handler sees it. The [withdrawal test](tests/test_gate.py) also checks the reverse order.

In your application, open one gate per worker on the same local file. Keep the file across restarts so retries can find earlier payments. The demo uses a temporary database and discards it on exit.

Keep `set_grant` in administrative code. Give the workflow only the ability to propose and execute under its verified identity. Send the request ID to a trusted review screen. Show the snapshot returned by `review` and pass that same snapshot to `decide` with the authenticated reviewer's choice.

Configure a trusted handler with signature `handler(connection, requester, request_id, action)`. Use only that connection for the effect, check affected rows and raise on failure. Leave transaction control to the gate. All workers must agree on what each action and identifier mean. A handler that commits early, sends a network request or silently does nothing breaks the contract.

## Check the evidence

### When does an approval expire?

The default window starts at proposal and lasts 300 seconds. A trusted host may set `ttl_seconds` from 1 through 86,400. The comparison is `created_ms <= now < expires_ms`. Time is sampled again at the decision and immediately before handler dispatch. The deadline applies to that final check. A pause after the check or a slow handler can put the commit past the deadline.

The [timing test](tests/test_timing.py) starts two milliseconds before expiry. A [SQLite trace callback](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Connection.set_trace_callback) advances a controlled clock during the reviewer permission lookup. The comparison holds the amount, actors, database operations and clock schedule fixed. Each cell reports **handler calls / committed payments**.

| Clock at reviewer lookup | [First version](https://github.com/vais-hnav/action-approval-gate/blob/ae7c1b1575d5d9f9cccc97e7a6b7105d3eeabea1/approval_gate/gate.py) | [Final time check](approval_gate/gate.py) |
| --- | --- | --- |
| 1 ms before expiry | 1 / 1 | 1 / 1 |
| Exactly at expiry | 1 / 1 | 0 / 0 |
| 1 ms after expiry | 1 / 1 | 0 / 0 |

The original gate reused the reading from the start of the transaction. It could also accept a late decision. These are controlled correctness measurements. They do not measure throughput or the frequency of delays on a real machine.

To reproduce the failure from a full clone, run these commands from the repository root. They extract the old code into a temporary directory, add the current timing tests and leave your checkout untouched. The first run should report three failed comparisons. The current version passes all three tests.

```sh
python3 - <<'PY'
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile

with tempfile.TemporaryDirectory() as folder:
    archive = Path(folder) / "before.zip"
    subprocess.run(["git", "archive", "--format=zip", "-o", archive, "ae7c1b1"], check=True)
    with ZipFile(archive) as source:
        source.extractall(folder)
    shutil.copy("tests/test_timing.py", Path(folder) / "tests")
    old = subprocess.run([sys.executable, "-m", "unittest", "tests.test_timing"],
                         cwd=folder, capture_output=True, text=True)
    print(old.stderr)
    assert old.returncode == 1 and "FAILED (failures=3)" in old.stderr
PY
python3 -m unittest -v tests.test_timing
```

### What if a write is skipped?

A successful SQL statement can change zero rows. The [write tests](tests/test_writes.py) install a temporary trigger in a disposable database that tells SQLite to [skip one statement](https://www.sqlite.org/lang_createtrigger.html#the_raise_function). Each run starts with an approved payment. A second connection reads the result.

| Skipped statement | [Before the fix](https://github.com/vais-hnav/action-approval-gate/commit/ee6dbfcf40e089a051f124d00204d55a365c600d) | Current result |
| --- | --- | --- |
| Insert payment | Marked executed with no payment | Still approved, zero payments |
| Mark request executed | Paid once, request still approved | Still approved, zero payments |
| Insert completion event | Paid once with no completion event | Still approved, zero payments |

The old gate returned `True` in all three cases. Now [each required write](approval_gate/_schema.py) must change one row. If it doesn't, the gate raises `sqlite3.IntegrityError` and rolls back. After removing the trigger, the test retries twice and finds one payment and one completion event.

A handler that commits early poses a different problem. Once SQLite commits the payment, the gate cannot roll it back. The gate temporarily installs a [SQLite authorizer](https://www.sqlite.org/c3ref/set_authorizer.html) to reject explicit transaction commands from the handler. It also checks that the transaction is still open when the handler returns, since a constraint violation can end it. These checks catch mistakes in trusted code. A custom handler still owns the job of checking its business writes and must leave the connection settings alone.

To repeat all nine write checks, run `python3 -m unittest -v tests.test_writes`.

### What survives a crash?

The [worker test](tests/test_recovery.py) uses a separate Python process and an abrupt exit without cleanup. A new SQLite connection checks integrity, the request, event history and ledger before retrying.

| Exit point | State on reopen | Payments | Completion events | Payments after retry |
| --- | --- | ---: | ---: | ---: |
| After insert, inside handler | Approved | 0 | 0 | 1 |
| After commit, before reporting success to parent | Executed | 1 | 1 | 1 |

A handler can run again after a rollback. The invariant is at most one **committed local effect per request** under the handler contract. These tests cover process termination on a local filesystem. They do not simulate disk failure or power loss.

### Would a broken gate pass?

The [history test](tests/test_histories.py) enumerates four steps from six choices. It can approve, deny, withdraw, execute, swap the payee or advance to expiry. After each step a separate calculation looks back through the inputs. Did the first valid vote approve or deny the request? Did a withdrawal or the deadline come before the first valid payment attempt? Across 1,296 sequences it compared 5,184 intermediate states with the request row, ordered events, handler calls and ledger. All agreed. Longer histories and arbitrary thread schedules remain outside that enumeration.

[Negative controls](tests/mutations.py) change one condition in each temporary copy. Each has to produce a specific assertion failure. An exception while importing the code, a database error or a timeout fails the experiment.

| Deliberate mistake | Test in the checkout | Observed failure |
| --- | --- | --- |
| Compare only action kind | `test_swapping_payee_never_dispatches_even_the_original` | One call instead of zero |
| Ignore organization on load | `test_other_organization_has_no_effect_with_matching_names_and_grants` | One call instead of zero |
| Accept the deadline itself | `test_expiry_during_reviewer_lookup` | One call and one row instead of zero |
| Call before refusing a pending request | `test_pending_call_cannot_hide_behind_rollback` | One call despite an empty ledger |
| Skip the live reviewer permission | `test_live_grants_even_when_invalidation_is_missing` | Missing grant did not block execution |
| Delete by ID alone within the organization | `test_exact_email_and_revision` | Missing stale-record error |
| Repeat dispatch while reporting a completed retry | `test_only_exact_action_and_actor_reach_handler` | Two calls instead of one |

The [effect tests](tests/test_effects.py) include a fault that removes a grant without the usual invalidation. The independent recheck still has to stop execution. The seven cases demonstrate sensitivity to those mistakes. They cannot rule out every possible defect.

## Where the boundary ends

- **Identity and consent.** The host authenticates the people and protects the review channel. A Python object or terminal input cannot establish human presence. An agent with database access, administrative methods, arbitrary Python execution or access to the underlying service could bypass the gate. See [OWASP's guidance on high-impact actions](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html#high-impact-action-integrity-controls) for additional deployment controls.
- **Time and storage.** Use a trustworthy shared wall clock and a protected local database. A clock rollback can reopen a time window. Restoring an older backup can remove evidence of consumption. Payloads, including messages, are stored in plaintext. Events record committed transitions only. They are neither a record of every attempt nor tamper-proof.
- **External delivery.** The local mailbox and payment ledger are simulations. SQLite cannot undo a transfer or recall a sent email. A separate delivery design would need durable intent, provider-specific deduplication where available and reconciliation of ambiguous outcomes. [Stripe's idempotent request documentation](https://docs.stripe.com/api/idempotent_requests) illustrates one provider's contract.
- **Capacity.** A writer can delay other workers. Keep handlers short. There is no background expiry job, retention policy or distributed coordination.

## Reproduce the checks

From the repository root with Python 3.12 or newer, run the following commands. The mutation checks need a writable temporary directory. They leave the source checkout unchanged.

```sh
python3 -m unittest discover -v
python3 -m tests.mutations
python3 -m approval_gate.demo
```

For style checks with Ruff installed, run `ruff check .` and `ruff format --check .`. For a strict type check, run `mypy --strict --python-version 3.12 approval_gate` with mypy installed. The [implementation log](IMPLEMENTATION.md) records the versions used.
