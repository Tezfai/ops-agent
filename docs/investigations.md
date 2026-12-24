# Investigating a duplicate charge

[Demo](demo.md) · [Architecture](architecture.md) · [API reference](api.md) · [Checkpoint](implementation-status.md)

| Task | Where to start |
| --- | --- |
| Work a case in the browser | [Operator walkthrough](#operator-walkthrough) |
| Send the requests from a terminal | [PowerShell example](#try-a-case-on-windows) |
| Implement polling, queue filters or activity | [Console API contract](#console-api-contract) |
| Choose a model or investigate a timeout | [Provider calls](#provider-calls) |
| Recover an interrupted run | [Boundaries and recovery](#boundaries-and-recovery) |
| Check what the automated suites cover | [Verification boundary](#verification-boundary) |

## Operator walkthrough

Follow the [console setup](../README.md#operator-console). In the local
analyst persona choose **Use sample request** in an empty queue or
**New case** to describe two synthetic CAD 29 charges,
create the case, select **Simulation · scripted model** and choose
**Investigate**. Reload to reconnect. Compare invoice
references, invoice totals, payment methods and capture times. Matching
amounts across different invoices do not establish a duplicate. Click a short reference to expand it.
A fresh demo has an eligible duplicate. Previously refunded evidence may
lead to a different decision. The queue counts the latest run per case.
Search by a displayed reference including its `#`, a customer or request
text. **Clear filters** resets both the search and state. Search and state
filters live in the URL fragment. Open a case and use its back link to restore the filtered list.
When one proposal spans multiple cases, following a sibling link retains the
original queue and filters. Standalone Review links open unfiltered Cases.
Refresh to see new work.

**Evaluations** is read-only for analysts, reviewers and auditors. The
paired comparison uses archived synthetic scenarios. Open **Development**
for independent historical reports. A missing or unverified report
shows recovery instructions. [Scoring and diagnostic details](evaluation.md)
explain why the two experimental arms have equal balanced scores.

**Reading the investigation panel.** The default provider in the sidebar or
mobile header applies to new work. Inside a case, compare **Requested model**
with **Last reported model** for that attempt. Before the first report,
an active run says **Not yet reported**. A terminal run with no valid report
says **Not reported**. A failed run can still show the model from an earlier
turn. The prompt version and initiating analyst belong to the run, even when
another analyst originally created a reused proposal.

Switch the local demo selector to Reviewer and choose Review. Open the
pending proposal and inspect its linked case, amount, actor and evidence
version. The pending review shows evidence from the first linked case
when available. If the target or another distinct capture on its invoice
is missing, the console withholds approval. Ask an analyst to investigate
the payment and reopen the proposal. Server-authorized rejection and
invalidation remain available. Compare the target invoice with unrelated
equal amounts. Capture times include seconds. A historical receipt preserves
the original refund even if payment data changes. Approve only in this
synthetic workflow, or choose a rejection reason. Invalidate is reserved
for stale proposals. After a connection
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

Start a [fresh temporary demo](../README.md#operator-console) and leave
it running. In a second PowerShell terminal use the local analyst persona.
Use the launcher's port if it differs from 8000. The launcher already
starts a worker. For a saved database follow [persistent setup](../README.md#persistent-development)
instead and start the worker separately.

```powershell
$base = 'http://127.0.0.1:8000'
$analyst = @{ 'X-Demo-Persona' = 'analyst' }
$body = @{
    customer_id = '11111111-1111-4111-8111-111111111111'
    request = 'I see two CAD 29.00 charges. Please investigate.'
} | ConvertTo-Json
$case = Invoke-RestMethod "$base/api/v1/cases" -Method Post -Headers $analyst -ContentType 'application/json' -Body $body
$path = "$base/api/v1/cases/$($case.id)"
$run = Invoke-RestMethod "$path/runs" -Method Post -Headers $analyst -ContentType 'application/json' -Body '{"provider":"mock"}'
$deadline = (Get-Date).AddSeconds(30)
do {
    $result = Invoke-RestMethod "$base$($run.status_url)" -Headers $analyst
    if ($result.state -notin 'queued','running') { break }
    Start-Sleep -Milliseconds 500
} while ((Get-Date) -lt $deadline)
$result | Select-Object id, state, decision, proposal_id, error_code
Invoke-RestMethod $path -Headers $analyst | ConvertTo-Json -Depth 5
Invoke-RestMethod "$path/events" -Headers $analyst | ConvertTo-Json -Depth 5
```

The client stops polling after 30 seconds. This leaves the run intact.
If still queued or running, check [worker health](api.md#health-probes)
and repeat the GETs with the same run ID. On a fresh seed expect
`completed`, `proposed` and a proposal ID. The pending proposal is for
CAD 29.00. Existing pending proposals can be reused. A prior approval
changes the evidence. No refund occurs in this walkthrough. Use the separate
[human review instructions](demo.md) to review the linked proposal.
The [API example](api.md#simulated-refund-workflow) exercises a direct
proposal in a separate session.

## Console API contract

All paths below use `/api/v1`. Shared mode also requires the existing
same-origin session and CSRF checks. Customer IDs are scoped on the server.
Cross-workspace guesses return 404.

| Route | Who | Result |
| --- | --- | --- |
| GET /console-config | Public | Demo flag and `default_provider` for new investigations. |
| GET /evaluations | Analyst, reviewer, auditor | Catalog v1. Fixed synthetic reports and matched pairs. No query parameters or paths. Missing measurements are nullable. |
| POST /cases | Analyst | 201 with ID. Send customer_id and a synthetic request of 1–500 characters. |
| GET /cases | Analyst, reviewer | Newest update first. Includes customer_alias and latest_run_state. Optional state, customer_id, since inclusive, until exclusive, limit and cursor. Use UTC dates with offsets. |
| GET /cases/{id} | Analyst, reviewer | Current display state, latest_run_id, latest listed evidence, proposal links and can_investigate. Eligible analysts also get provider options, availability and safe reasons. |
| POST /cases/{id}/runs | Analyst | 202 with id, state and status_url. Submit a provider name only. Matching submissions share the active attempt. A different active target or pending review returns 409. |
| GET /runs/{id} | Analyst, reviewer | State, attempt, initiated_by, provider, label, requested_model, requested_revision, observed_model, prompt_version, provider_calls, timestamps, tool events, decision, reasons, error_code and proposal links. |
| GET /cases/{id}/events | Analyst, reviewer, auditor | Chronological audit records. Analysts and reviewers see the full timeline. Auditors see only committed approval, rejection and invalidation events on terminal proposals. A reused proposal can have earlier history. |
| GET /proposals | Analyst, reviewer, auditor | No parameters: array. Supply `status`, `limit` or `cursor` for a page, oldest first. Status is pending, approved, rejected or invalidated. Rows include `refund` or null. Auditors see terminal proposals only. |
| GET /proposals/{id} | Analyst, reviewer, auditor | Proposal and receipt. Only analysts and reviewers receive `invoice_id`, `case_ids`, `evidence_version`, `current_evidence_version`, `stale_reason` and `review_actions`. |

The run label comes from its persisted provider. The worker records the latest
valid `reported_model` from a model turn as `observed_model` in the same
transaction as that turn. It accepts identifiers of up to 50 characters
including namespace and tag separators. A missing or invalid report leaves
the previous observation intact, or null if none was recorded. A lost lease
or revoked access prevents a new observation. No historical rows were
rewritten. Older workers assigned `scripted-v1` directly.

Decisions, errors, tool targets and reasons may be null. Proposal actors,
decision metadata and receipts may also be null. Evidence fields can be
absent for a restricted view. Missing evidence never authorizes confirmation.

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
or running. The worker produces completed, failed and timed_out terminal
states. The API also reserves cancelled as terminal. A new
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
| no_refund | The worker found no conflicting candidate or ambiguity after checking the listed evidence again. |
| possible_duplicate | The provider returned no refund despite a possible duplicate. The worker requests clarification and leaves the ledger untouched. Inspect the invoice before another investigation. |
| multiple_candidates | Two or more invoice pairs could be duplicates. The worker cannot choose between them using the supplied evidence. Check the disputed charge with the customer. |
| clarify | Inspect decision_reason. Compare invoice amount and currency for amount_mismatch or currency_mismatch. Check capture times or ask which charge is disputed for ambiguous evidence. For evidence_changed, resolve any linked blocker first, then start a fresh investigation. |
| existing_proposal_stale | An existing pending proposal needs human review even when the model no longer finds a duplicate. Read blocking_proposal_id and stale_reason. |
| multiple_pending_reviews | Multiple stale proposals match the listed evidence. No single link is inferred. Use the scoped pending queue to inspect them; the case needs information, not automatic resolution. |
| policy_refused | The backend refused a proposal on current evidence. Check the tool reason. A blocked attempt due to changed evidence, multiple candidates or an unclear charge on another invoice can instead end in clarification. |
| Other error or timeout | Incomplete investigation. Never display it as a successful negative decision. |

## Provider calls

**Live timing example.** The [benchmark](live-benchmark.md#results) records
current timings. The earlier [December 24 API run](owner-setup.md#five-case-api-check)
took 27.923–40.121 seconds per investigation. The earlier PowerShell
example stops polling after 30 seconds. If still active, read the same
status URL again. A client wait ending, `provider_timeout` and
`provider_truncated` are distinct events. Only the last two indicate
a failed or timed-out provider turn.

The [owner checklist](owner-setup.md) covers setup. Use the persistent
development launcher or `python -B -m scripts.demo --provider ...` for
optional providers. The temporary demo defaults to the scripted provider.
The optional provider must match `MODEL_PROVIDER` on the API and worker.
An empty request uses the configured default for mock or local. Hosted
inference requires `{"provider":"openai"}`, enabled settings and the seeded
customer in the demo workspace. The browser requires confirmation for each
hosted submission. A disabled provider returns 422, missing required
settings return 503 and a case outside hosted scope returns 403. Models,
URLs, revisions and prompt overrides supplied by clients are rejected.
An explicit `{"provider":"mock"}` always selects the built-in provider.

External runs pin `investigation-v3`. Each turn allows one kind of answer.
The first offers only `list_payments`. The second offers no tools and
requires a structured action, which the worker converts into the existing
`propose_refund` call or a decision. Offering both together in v2 let a
model [contradict itself](live-benchmark.md#what-was-broken). Payments are
grouped by invoice with a captured count and short names such as `P2`. Both
providers see the same capture times, status, amounts, currencies, invoice
totals, method groups, refund flags and completeness. Database IDs stay on
the server. The local model gets shorter rules and a single answer field. They receive no original request text, customer name, raw
payment method or identity from the case. The backend accepts only a
strict decision or a single allowed tool call. A proposal requires an
observed payment, fresh evidence and backend eligibility.

The worker makes a single non-streaming request per turn without redirects,
environment proxies or automatic retries. Local calls use the configured
loopback Chat Completions endpoint. Hosted calls use the OpenAI Responses
endpoint with storage disabled and a 1,500-token output cap, which includes
any hidden reasoning. The local output cap defaults to 3072 and is limited
to 4096. Ollama's context window must also hold the prompt. Responses over 128 KiB fail.
The local revision is an operator-supplied pin. The doctor compares a
configured hexadecimal digest or prefix of at least 12 characters when
Ollama provides a digest. A reported model name alone cannot establish
which weights ran.

| Control | Behavior |
| --- | --- |
| Run deadline | From enqueue, 180 s for mock, `LOCAL_RUN_SECONDS` (180) or `HOSTED_RUN_SECONDS` (90). External limits accept 1–600 s. |
| Time per call | Up to 75 s local or 30 s hosted, reduced to leave two seconds for persistence before the run deadline. |
| Hosted usage | `HOSTED_DAILY_CALL_LIMIT` defaults to 10 and accepts 1–1000. Reservations across all workers in the same database count for 24 hours, including failures. A run can stop before turn two if the limit is reached. |
| Local concurrency | A database lock serializes reservations. A worker encountering an occupied local slot yields its claim for a later poll. |
| Interrupted response | A committed reservation without a confirmed effect for the same step cannot be sent again. An eligible restart stops with `provider_response_unknown`. Billing may already have occurred. |
| Settings changed | A worker rejects a different provider, model, local revision or prompt. Restart API and worker together. |

The status response lists each reserved turn in `provider_calls`. PostgreSQL
protects reservation times and permits one outcome while the run is active.
Completed call records cannot be edited or deleted. A null
finish reason means no response was committed. Duration and token counts
may be null. A successful provider finish can still lead to a blocked tool
or rejected decision. Confirm the final state and proposal separately.
No raw provider bodies or private reasoning are stored.

## Boundaries and recovery

- The current head is `0008_runtime_health`. Stop both old processes,
  back up, migrate and verify [shared grants](operations.md#migrate-and-verify-two-service-accounts)
  where applicable. Restart the worker before routing shared API traffic.
- For a stalled case, keep the run ID and check `GET /health/worker`.
  Missing or stale polls, old queued work and overdue leases can all make
  shared readiness return 503. Inspect the [worker signal](operations.md#monitor-the-worker-separately)
  and the original run before submitting another investigation.

- The script examines all payments for the case customer. It does not interpret
  natural language or follow instructions embedded in the report. It receives
  method group numbers, never raw payment method identifiers. More than 100
  payments fails closed. Shared membership is checked for each effect using
  the initiating issuer and subject, without retaining session credentials.
- The worker uses PostgreSQL row locks with SKIP LOCKED, a random claim token,
  a 30-second initial lease and a bounded deadline from enqueue. An external
  reservation adjusts the lease to its call budget plus persistence time.
  No session remains open for a model call. One list and at most one
  proposal are permitted. The default simulation needs no inference service.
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
- Migration 0007 adds the provider allowlist, immutable run target, requested
  revision and per-turn reservation table. Downgrade refuses to discard
  external runs or call history. Stop old API and worker processes before
  migration, including any previous mock-only workers.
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

## Verification boundary

Run `./scripts/dev.ps1 demo-check` after building the console to exercise
the actual four-capture seed with a separate worker. The walkthrough
uses the same customer twice. After approval, the prior refund and two
unrelated invoices produce a second case with no new proposal. The
isolated browser suite below also tests a customer with just two payments
on distinct invoices.

Run `./scripts/dev.ps1 verify` from the project root for the same backend
checks as GitHub Actions, including crash recovery in an isolated schema.
For the packaged services, `./scripts/dev.ps1 recovery` waits out a real
lease after a post-commit crash, verifies the exact receipt on replay, then
restores an in-memory backup into a new database. A second isolated
database checks shared roles, API access to the completed run and evidence,
reviewer approval, receipt replay and missing or stale worker alerts. See the
[operations runbook](operations.md) for the measured results and how to
correlate the queue request, worker steps and approval without logging evidence.
Run `./scripts/dev.ps1 browser` for the separate isolated Playwright checks.
They reload an active run, check its ID, exercise two reviewer contexts,
replay a receipt, verify one refund, and cover rejection and separate invoices.
The harness holds the model until the browser confirms the same running ID.
Two approval requests must reach the test server before either proceeds.
Both contexts use the same demo reviewer. The separate PostgreSQL test
uses two distinct reviewers with a fake identity provider. It checks the
winning actor, proposal target and full receipt against the committed rows.
A separate test drops a successful response after the server has processed it.
The seven scripted scenarios also exercise a replacement while confirming, a rival
decision, stale evidence at an unchanged version and post-approval corrections.
Only the Python harness changes synthetic evidence in its disposable schema.
The browser checks the requested and observed model before and after releasing
the worker. An eighth workflow runs the local provider through a mock HTTP
transport and verifies one refund after reviewer approval and reload.
Two additional browser tests cover synthetic historical attribution and
explicit hosted consent. None contacts an inference service.

The harness runs `web/response-body.spec.js` once alongside the duplicate
scenario. To run it independently after installing the web dependencies,
use `npm.cmd --prefix web test -- response-body.spec.js --workers=1`.
These tests use in-memory response streams. The browser scenario also
delivers idle identity check headers, waits for the console to start reading
the body, refreshes successfully, then finishes the older 401. The reviewer
must still be able to open and dismiss the confirmation.
