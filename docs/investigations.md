# Investigation handoff

[Project plan](../OPS_AGENT_BUILD_GUIDE.md) · [Checkpoint](implementation-status.md) · [Setup](../README.md)

## Verification boundary

Run `./scripts/dev.ps1 verify` from the project root for the same backend
checks as GitHub Actions, including crash recovery in an isolated schema.
Run `./scripts/dev.ps1 browser` for the separate isolated Playwright checks.
They reload an active run, check its ID, exercise two reviewer contexts,
replay a receipt, verify one refund, and cover rejection and separate invoices.
The harness holds the model until the browser confirms the same running ID.
Two approval requests must reach the test server before either proceeds.
Both contexts use the same demo reviewer. The separate PostgreSQL test
uses two distinct reviewers with a fake identity provider. It checks the
winning actor, proposal target and full receipt against the committed rows.
A separate test drops a successful response after the server has processed it.
The seven scenarios also exercise a replacement while confirming, a rival
decision, stale evidence at an unchanged version and post-approval corrections.
Only the Python harness changes synthetic evidence in its disposable schema.

The harness runs `web/response-body.spec.js` once alongside the duplicate
scenario. To run it independently after installing the web dependencies,
use `npm.cmd --prefix web test -- response-body.spec.js --workers=1`.
These tests use in-memory response streams. The browser scenario also
delivers idle identity check headers, waits for the console to start reading
the body, refreshes successfully, then finishes the older 401. The reviewer
must still be able to open and dismiss the confirmation.

## Operator walkthrough

Follow the [console setup](../README.md#operator-console). In the local
analyst persona choose New case, describe two synthetic CAD 29 charges,
create the case and choose Investigate. Reload to reconnect. Compare invoice
references, invoice totals, payment methods and capture times. Matching
amounts across different invoices do not establish a duplicate. Click a short reference to expand it.
A fresh demo has an eligible duplicate. Previously refunded evidence may
lead to a different decision. The queue counts the latest run per case.
Search and state filters live in the URL fragment. Open a case and use its back link to restore the filtered list.
When one proposal spans multiple cases, following a sibling link retains the
original queue and filters. Standalone Review links open unfiltered Cases.
Refresh to see new work.

Switch the local demo selector to Reviewer and choose Review. Open the
pending proposal and inspect its linked case, amount, actor and evidence
version. The pending review shows evidence from the first linked case
when available. If the target payment is missing, the console withholds
approval. Ask an analyst to investigate the payment and reopen the proposal.
Server-authorized rejection and invalidation remain available. Compare the target invoice with unrelated equal amounts.
Capture times include seconds. A historical receipt preserves the original
refund even if payment data changes. Approve only in this synthetic workflow, or choose a rejection
reason. Invalidate is reserved for stale proposals. After a connection
failure, check the refreshed proposal before retrying. Activity opens
case timelines for analysts and reviewers. Auditors see terminal proposal
history. Shared mode uses the OIDC workspace login and never shows a role
switcher. On return to a shared tab the console closes confirmations and
hides evidence until identity is verified. Visible shared sessions also
check identity every minute. Identity and logout requests time out after
eight seconds. A timeout during verification requires a retry.

An action denial can leave your session active. If sign-out is unconfirmed,
stay at the device and choose Retry sign out. The console checks the actor,
workspace, role and session before submitting again and stops if they changed.
If membership ends while signed in, choose End original session. This sends
only the original session's CSRF token. A different session cannot be
terminated with that token. Older responses cannot dismiss the warning.
If the page reloads, the original token is deliberately not retained:
use Sign in to select the workspace again. Identity response ordering is
separate from session/data ownership. Dependent proposal, case, run, event and
pagination requests retain a session owner and local screen cancellation, so
an unchanged identity check does not stop loading or polling and an abandoned
screen cannot publish a late failure or start a follow-up request in the new
session state. The client checks ownership when headers arrive and again
after reading JSON. An obsolete body cannot change the current identity.
A current identity denial still hides the workspace if its body is unreadable.
Access denial alone does not confirm logout. Playwright simulates these
session transitions. Live OIDC remains unverified.

## Try a case on Windows

Use synthetic data only. Start Docker Desktop. For a clean checkout run
`./scripts/dev.ps1 setup` once. On an existing checkout with dependencies
and an initialized demo, run `./scripts/dev.ps1 migrate` to upgrade without
reseeding. Start `./scripts/dev.ps1 start` and `./scripts/dev.ps1 worker`
in separate PowerShell terminals. Stop either with Ctrl+C.

In a third terminal, use the local analyst persona.

```powershell
$base = 'http://127.0.0.1:8000'
$analyst = @{ 'X-Demo-Persona' = 'analyst' }
$body = @{
    customer_id = '11111111-1111-4111-8111-111111111111'
    request = 'I see two CAD 29.00 charges. Please investigate.'
} | ConvertTo-Json
$case = Invoke-RestMethod "$base/api/v1/cases" -Method Post -Headers $analyst -ContentType 'application/json' -Body $body
$path = "$base/api/v1/cases/$($case.id)"
$run = Invoke-RestMethod "$path/runs" -Method Post -Headers $analyst -ContentType 'application/json' -Body '{}'
Invoke-RestMethod "$base$($run.status_url)" -Headers $analyst | ConvertTo-Json -Depth 5
Invoke-RestMethod $path -Headers $analyst | ConvertTo-Json -Depth 5
Invoke-RestMethod "$path/events" -Headers $analyst | ConvertTo-Json -Depth 5
```

Repeat the GETs to refresh. A fresh seed produces one pending proposal for
CAD 29.00. Existing pending proposals can be reused. A prior approval
changes the evidence. No refund occurs in this walkthrough. Use the separate
[human review instructions](../README.md#simulated-refund-workflow) to review.

## Console API contract

All paths below use `/api/v1`. Shared mode also requires the existing
same-origin session and CSRF checks. Customer IDs are scoped on the server.
Cross-workspace guesses return 404.

| Route | Who | Result |
| --- | --- | --- |
| POST /cases | Analyst | 201 with ID. Send customer_id and a synthetic request of 1–500 characters. |
| GET /cases | Analyst, reviewer | Newest update first. Includes customer_alias and latest_run_state. Optional state, customer_id, since inclusive, until exclusive, limit and cursor. Use UTC dates with offsets. |
| GET /cases/{id} | Analyst, reviewer | Current display state, latest_run_id, latest listed evidence, proposal_id or blocking_proposal_id, proposal_status, stale_reason, decision_reason and can_investigate. |
| POST /cases/{id}/runs | Analyst | 202 with id, state and status_url. Send {} or {"provider":"mock"}. Concurrent submissions share the active attempt. Pending review returns 409. |
| GET /runs/{id} | Analyst, reviewer | State, attempt, actor, model label, timestamps, tool results, decision, decision_reason, error_code, proposal_id, blocking_proposal_id and stale_reason. |
| GET /cases/{id}/events | Analyst, reviewer, auditor | Chronological audit records. Analysts and reviewers see the full timeline. Auditors see only committed approval, rejection and invalidation events on terminal proposals. A reused proposal can have earlier history. |
| GET /proposals | Analyst, reviewer, auditor | No parameters: array. Supply `status`, `limit` or `cursor` for a page, oldest first. Status is pending, approved, rejected or invalidated. Rows include `refund` or null. Auditors see terminal proposals only. |
| GET /proposals/{id} | Analyst, reviewer, auditor | Proposal and receipt. Only analysts and reviewers receive `invoice_id`, `case_ids`, `evidence_version`, `current_evidence_version`, `stale_reason` and `review_actions`. |

Case, activity and paged proposal responses contain items and next_cursor. Default page
size is 25, maximum 100. Pass next_cursor unchanged with the same filters.
Refresh the first page when case updates reorder the queue. Activity is ordered
by occurrence time then event ID. A cursor checks its last event's position
in the authorized timeline. If earlier history appeared (e.g. a linked
proposal predates the case), `409 activity_changed` means discard the old
pages and reload from the start. Discard cached cursors on upgrade.
Each entry includes actor_id, actor_type and
a limited details object. Auditors never receive the case text, pending
proposal, tool evidence or active run through this feed.

The same proposal contract applies to `/refund-proposals`. Start with
`GET /api/v1/proposals?status=pending&limit=25`. A proposal can be reused
across cases or created directly without a case. `evidence_version` is the
opaque stored fingerprint, null for legacy rows. It is not proof of current
eligibility. `current_evidence_version` describes the current pending evidence
(null for terminal proposals). `review_actions` is caller-specific: valid
pending proposals normally allow an independent reviewer to approve or reject;
stale ones allow invalidation instead of approval. An unknown shared initiator
allows only invalidation. Analysts, self-reviewers and terminal details have
no actions. These fields are advisory, not a substitute for locked checks.

Bind confirmation to the selected ID, version, evidence versions, payment,
amount and currency. Discard it if the target, status or permissions change.
Use the captured `version` for the review body's `expected_version`. Reload
detail after a conflict; do not infer approval availability from `pending`.
Top-level `amount_cents` and `currency` describe the current payment. Only
`refund.amount_cents` and `refund.currency` describe the committed refund,
even after a payment correction. Lists join the receipt in the scoped query.

The API counts queued and running attempts under a PostgreSQL transaction
lock for the workspace. RUN_ACTOR_LIMIT defaults to 4 per analyst within
a workspace and RUN_WORKSPACE_LIMIT to 16 total. Both are positive integers
configured identically across API processes. A new submission at capacity
returns 429 with Retry-After of 5 seconds. An active retry for the same case
returns its current status URL even when the workspace is full.

After reload, read the case then fetch its latest run. Poll only while queued
or running. Terminal states are completed, failed and timed_out. A new
submission after a terminal attempt creates the next attempt for the same
case unless review is pending. Always check proposal_id separately and
fetch the live proposal before showing review controls. If blocking_proposal_id
is present, fetch that record instead. A linked stale pending proposal blocks a
new attempt until a reviewer invalidates or rejects it. Show stale_reason
separately from the decision or tool refusal. Review never rewrites the run.
Always check the live status before offering a reviewer action. Review
requires the existing version, identity and approval idempotency checks.

| Observation | Meaning |
| --- | --- |
| proposed | A proposal was created or reused. Its current status comes from the proposal endpoint. |
| no_refund | The script saw no duplicate candidate in the listed evidence. |
| clarify | Inspect decision_reason. Compare invoice amount and currency for amount_mismatch or currency_mismatch. Check capture times or ask which charge is disputed for ambiguous evidence. For evidence_changed, resolve any linked blocker first, then start a fresh investigation. |
| existing_proposal_stale | An existing pending proposal needs human review even when the model no longer finds a duplicate. Read blocking_proposal_id and stale_reason. |
| multiple_pending_reviews | Multiple stale proposals match the listed evidence. No single link is inferred. Use the scoped pending queue to inspect them; the case needs information, not automatic resolution. |
| policy_refused | The backend blocked an attempted proposal. Show the specific reason from the tool event. |
| Other error or timeout | Incomplete investigation. Never display it as a successful negative decision. |

## Boundaries and recovery

- The script examines all payments for the case customer. It does not interpret
  natural language or follow instructions embedded in the report. It receives
  method group numbers, never raw payment method identifiers. More than 100
  payments fails closed. Shared membership is checked for each effect using
  the initiating issuer and subject, without retaining session credentials.
- The worker uses PostgreSQL row locks with SKIP LOCKED, a random claim token,
  a 30-second lease renewed between short steps and a 180-second deadline from
  enqueue. No session remains open for a model call. One list and at most
  one proposal are permitted. No paid, hosted or GPU provider is enabled.
- Proposal, audit, tool event and run link commit together. Restart the worker
  after an interruption. After lease expiry it resumes from stored evidence or
  reconciles the committed link without dispatching another proposal. Check
  the status URL before submitting a new attempt. A timeout or revoked actor
  can leave a previously committed proposal visible to authorized reviewers.
- The worker caps lock waits at 500 ms and statements at 3 seconds, shortening
  both for the remaining lease and deadline. PostgreSQL 17 also limits the
  transaction. A timeout rolls back the current step. Another case can run
  immediately and the interrupted run is eligible again on lease expiry.
- Before completing a decision or creating/reusing a proposal the worker locks
  the customer, invoices and bounded payment set and compares the current
  evidence to the list snapshot in that same transaction. Changed evidence
  results in `clarify` / `evidence_changed`, not a new or reused proposal.
  A blocked proposal attempt remains visible in the tool history. A previously
  committed proposal is reconciled on restart, not dispatched again.
- A proposed target narrows the stale check to its invoice. Without a target,
  consider listed payments on invoices with at least two listed rows. A unique
  stale match is linked separately. This is not free-text invoice selection.
  A model clarification requires a reason; `no_refund` must not have one.
  Invalid combinations fail as `malformed_response`.
- Migration 0005 adds tables and constraints. Migration 0006 backfills and
  checks the full proposal-to-customer chain, makes tool history append-only,
  and records clarification reasons and blocking proposals. Stop API and
  worker before upgrading and allow time for the table locks and backfill.
  A historical mismatch stops migration for manual investigation. Downgrade
  refuses to discard cases. Restore a pre-upgrade backup into a separate database and check
  counts before switching if rollback is necessary.
- Reproduce the worker checks with
  `./scripts/dev.ps1 test -PytestArgs tests/test_integration.py,-k,test_run`.
  The crash test exits a child process after commit and expires the lease in
  its disposable schema. It never modifies the demo database.
