# Original build plan

A reviewer approves a payment of EUR 125.00 to North Mill. Before a worker runs it, the destination changes to South Mill. Two workers then retry the original request. Which payments actually reach the ledger?

The gate should allow one payment to North Mill. A second reviewer would add a vote without resolving the more basic question of what the first person approved. Start with one independent human and check the whole path from review to the committed change.

## The smallest useful experiment

Use the same fictional inputs with direct access and through the gate. First establish that the ledger accepts the changed account and repeated writes. Then inspect it after each gated attempt. Check the recipient and amount as well as the number of rows.

| Change one thing | Evidence to look for |
| --- | --- |
| Swap an account after approval | No payment to the replacement |
| Retry the reviewed payment concurrently | One committed payment |
| Replace a record under the same ID | The new revision survives |
| Deny an email, then retry | An empty mailbox |
| Revoke authority before execution | No effect, even if authority is later restored |
| Reuse an identity in another organization | No access to the first organization's approval |
| Interrupt execution before commit | Neither the effect nor its completion survives |

## Build order

1. **Establish direct access.** Define strictly typed payments, deletions and emails. Put the fictional ledger, versioned records and mailbox in SQLite. Inspect them independently.
2. **Bind review to execution.** Let the host supply identities and action-specific grants. Bind the request key to one actor and payload. Give a separate reviewer the exact details. Allow denial and revocation. Check permissions, expiry and single use under the same write lock that protects the local change and its audit event.
3. **Repeat the experiment.** Provide a deterministic offline comparison and let a person make the decisions at a terminal. Keep the scenarios separate from the library.
4. **Try to falsify the result.** Compare an independent state model with persisted rows, race workers, interrupt transactions and check that the tests reject deliberately broken variants. Measure any weakness before changing the implementation.
5. **Reproduce the evidence.** Verify the published history, examples and documentation, then run the checks from a fresh clone and an installed wheel on Python 3.12 and 3.13.

## What counts as a pass

An ineligible attempt must stop before invoking the handler. A qualifying request can commit at most one exact effect. A retry after a lost response must be distinguishable from a new execution. Inspect both handler inputs and rows from another connection. An error message alone cannot establish that an action stopped.

The application owns authentication, protected storage and trusted handlers. The atomicity claim ends at local SQLite writes within the gate's transaction. No real money, external email, user files, hosted service or model is involved.
