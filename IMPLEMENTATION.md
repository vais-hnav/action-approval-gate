# Implementation log

[Original question](PLAN.md) · [Planning commit](https://github.com/vais-hnav/action-approval-gate/commit/8f53764adbb8239f4f6c9e4239c94cc08c9afeda)

Each test count below is for the full suite at that point, run separately with Python 3.12 and 3.13.

## 1. Give the worker direct access

The [sandbox](approval_gate/sandbox.py) has no uniqueness constraint on the ledger's request ID. That makes duplicate calls visible. With one invoice key, [the direct test](tests/test_actions.py) recorded EUR 125.00 to South Mill and two more payments of EUR 125.00 to North Mill. It also checked the mailbox contents and confirmed that replacing record 42 allocates a different revision.

[Phase 1](https://github.com/vais-hnav/action-approval-gate/commit/a235b9524e64becc334dd1eb875c43362ae771a6) · 6 tests passed on each version. Ruff lint and formatting passed.

## 2. Make the decision and the effect agree

The [gate](approval_gate/gate.py) takes a SQLite writer lock before checking the request. Eight workers with separate connections raced one approval. One reached the handler and seven received the completed-retry result. A second connection saw one payment.

A separate [failure test](tests/test_gate.py) stopped the final event insert after the handler had written a payment. The payment disappeared on rollback, the request remained approved, and a retry committed one payment. This is why the handler must keep every change in the supplied transaction.

[Phase 2](https://github.com/vais-hnav/action-approval-gate/commit/a75eb3b874d98c354171d3405516a321ceb08908) · 17 tests passed on each version. Ruff lint and formatting passed.

## 3. Let Jo decide

The [terminal demo](approval_gate/demo.py) compares the ledger after the same three attempts with and without review. Two workers retry the approved payment. The gated ledger held only the North Mill row. A signed invoice replaced a draft before deletion and survived. Two attempts to execute the denied message left the mailbox empty.

In the interactive run, approving the payment and message while denying deletion left one row in each of the three tables. Closing input at the first prompt stopped before any decision.

[Phase 3](https://github.com/vais-hnav/action-approval-gate/commit/ae7c1b1575d5d9f9cccc97e7a6b7105d3eeabea1) · 22 tests passed on each version. Ruff and the wheel build passed.

## 4. Catch a deadline crossed during validation

The first version read the clock just after acquiring the writer lock. The [timing test](tests/test_timing.py) started two milliseconds before expiry and advanced the clock during the reviewer lookup. At the deadline and a millisecond later, the old gate invoked the handler and committed one payment in each case. Both comparisons failed on both runtimes.

The final clock sample now follows the permission lookups and action decoding. Each of those two cases produced zero calls and zero rows. The control one millisecond before expiry stayed at one call and one row. The deadline governs admission. Once admitted, a transaction can finish later.

[Phase 4a](https://github.com/vais-hnav/action-approval-gate/commit/11c4d347912706b1e08815445a8a2ab0cb2d3d45) · 25 tests passed on each version. Ruff passed.

## 5. Check what survived a crash

A [child process](tests/test_recovery.py) exited once inside the payment handler and once just after a successful commit. On reopening each database the observer found zero and one payment respectively. Retrying each request left exactly one payment. In a separate race, an uncommitted payment remained invisible while another connection attempted withdrawal. The withdrawal lost to the admitted transaction.

The [independent calculation](tests/test_histories.py) picked the first valid vote and the first effective execution or withdrawal from each input sequence. The request, events, handler calls and ledger matched after all 5,184 steps. [Seven deliberately broken variants](tests/mutations.py) each produced their expected assertion failure. One called the handler before rejecting a pending request, leaving a clean ledger after rollback. Only the call observation exposed it.

[Phase 4b](https://github.com/vais-hnav/action-approval-gate/commit/1d6738831e81b6390e431b65330468de1494dc70) · 34 tests passed and seven mutations were detected on each version. Ruff flagged a long string in the negative controls. Splitting it preserved the results and cleared lint.

A fresh public clone reproduced the suite counts at all five implementation commits above. Running the new timing tests against the phase 3 code also exposed an expired decision that the original gate accepted. Both runtimes failed the same three comparisons.

## 6. Run from a clone, a source archive and a wheel

The first source archive contained the test modules but omitted the test package marker and the mutation runner. Discovery found zero tests and the negative controls could not start. The [manifest](MANIFEST.in) now includes both files and all four documents. After unpacking the rebuilt archive, 34 tests passed and the runner detected all seven mistakes on both runtimes.

The [documented commands](README.md#run-the-experiment) worked from a fresh public clone. The scripted output matched line for line. Changing only the deletion decision changed the record count from one to zero. The [library example](HOW_IT_WORKS.md#use-the-library) and its withdrawal variant also ran against the installed package outside the checkout. The wheel passed all 34 tests in each clean environment. A separate install from the public clone with `python3 -m pip install .` ran the offline demo successfully.

[Phase 5](https://github.com/vais-hnav/action-approval-gate/commit/f94af393574d08be87f9b8844ba0943f1142d407) · Python 3.12.14 with SQLite 3.53.1 and Python 3.13.17 with SQLite 3.50.4 on macOS. Ruff 0.17.8 passed lint and formatting. The sequence diagram parsed with Mermaid. Local links, heading anchors and public references resolved. No external email or payment service was involved.
