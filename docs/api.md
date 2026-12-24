# Backend API reference

[Operator walkthrough](demo.md) · [Case and run endpoints](investigations.md#console-api-contract) · [Architecture](architecture.md)

Use this reference for direct API clients. The [three-minute demo](demo.md)
uses the console, which also shows the linked case and review evidence.

| Goal | Example | Expected result |
| --- | --- | --- |
| Follow the agent from a case to a proposal | [Queue and poll an investigation](investigations.md#try-a-case-on-windows) | The run links to evidence and a pending proposal. |
| Test approval retries without the agent | [Create a direct proposal and replay approval](#simulated-refund-workflow) | Two successful responses share one ledger ID. |
| Diagnose a stalled run | [Health probes](#health-probes) | Check worker progress independently of API liveness. |

Use a **fresh temporary demo for each example**. An approval changes the
evidence for the next investigation.

## Identity and workspace permissions

Local development needs no identity account or key. `APP_ENV=local` and
`AUTH_MODE=local_demo` are the defaults. Send `X-Demo-Persona: analyst`,
`reviewer` or `auditor` **on each request** to the loopback API. These
fixed personas can see only the seeded customer in `local-demo`. Local personas
simulate identity. Never proxy or publish the local demo. The local
agent uses the limited `worker` persona and has no review tool.

`GET /api/v1/me` returns the actor ID, role, workspace, capabilities,
simulation label and (shared mode only) a CSRF token. Health checks remain
public. Each legacy path below uses the **same handler** as its v1 route.

| Operation | Legacy | v1 | Permission |
|---|---|---|---|
| GET | `/payments` | `/api/v1/payments` | Analyst, reviewer, local worker |
| GET list or `/{id}` | `/refund-proposals` | `/api/v1/proposals` | Analyst and reviewer. Auditor sees terminal history only |
| GET | `/refunds` | `/api/v1/refunds` | Analyst, reviewer, auditor |
| POST | `/refund-proposals` | `/api/v1/proposals` | Analyst or local worker |
| POST `/{id}/approve`, `/reject` or `/invalidate` | `/refund-proposals` | `/api/v1/proposals` | Reviewer only |

Missing identity returns 401, denied capability or membership 403, and
inaccessible objects 404. POST bodies must be fixed length, at most 16 KiB.
Do not send actor or role fields. The original `created_by` survives proposal
reuse. A shared reviewer cannot decide their own proposal, even after changing
roles. For old pending records with an unknown initiator, invalidate and
investigate again. Already approved receipts remain in authorized history.

See the [OIDC owner checklist](owner-setup.md#shared-identity) for the
callback, login, session lifetime, membership checks and access revocation.

## Health probes

Keep these unauthenticated GET routes private at the network boundary.
They require no identity or inference. The API checks the configured
HTTPS Host for shared requests outside these three paths. Only an
[explicitly configured peer](operations.md#configure-one-public-origin)
can supply the HTTPS scheme over private HTTP.

| Path | 200 | 503 reason |
| --- | --- | --- |
| `/health/live` | `status=live` while the API is serving | No dependency checks |
| `/health/ready` | `status=ready` with `schema_revision` at the migration head | `database_unavailable` or `schema_not_at_head`. Shared mode also checks `database_permissions` and all worker reasons. |
| `/health/worker` | `status=ready` with recent worker progress and no overdue work | `worker_missing`, `worker_stale`, `worker_backlog`, `worker_lease_expired` or `database_unavailable` |

A 503 returns `status=not_ready` and a sanitized `reason`. Route on
readiness, restart based on process health and investigate
[worker alerts](operations.md#monitor-the-worker-separately) separately.
The local API can be ready before the demo worker starts.

## Durable investigations

To request an explicitly configured local model, send `{"provider":"local"}`
to `POST /api/v1/cases/{case_id}/runs`. Read `GET /api/v1/runs/{run_id}`
until terminal. Compare `provider`, `requested_model`, `requested_revision`,
`observed_model` and `provider_calls`. A 202 response only confirms queue
acceptance. Verify the decision and proposal separately. The standard
demo selects mock. See [local configuration](owner-setup.md#local-model-with-ollama).

Follow the [PowerShell walkthrough and API contract](investigations.md)
to queue a case, restart the worker or reconnect to the result. The temporary demo starts its own
worker. Use a separate worker terminal for the persistent setup. The default demo needs no model key. The analyst
opens a case and starts a run. Only a reviewer can approve, reject or
invalidate a proposal. A blocked tool attempt is recorded as an investigation
failure, distinct from a correct no-refund result. Currency and amount
mismatches require clarification. The worker compares the listed evidence
again before a decision, proposal creation or reuse. Changed evidence
requires a fresh investigation. A linked stale pending proposal blocks
retry until a reviewer invalidates or rejects it. Multiple stale matches
require human clarification. The worker does not choose one arbitrarily.

For the review queue use `GET /api/v1/proposals?status=pending&limit=25`.
Pass `next_cursor` back as `cursor` with the same filters. Requests without
query parameters still return an array. The analyst/reviewer detail response
includes the invoice, linked case IDs, stored and current evidence versions,
`stale_reason` and server-derived `review_actions`. Pending does not mean
approvable. A refreshed target requires a fresh confirmation if it changes.
Use the separate proposal `version` for review actions. For approved history
use the nested `refund` amount and currency. Current payments can change.
Reviewers can open **Review → Proposal history**. Auditors see terminal
history only. If activity pagination returns
`409 activity_changed`, reload the timeline from the first page.

The local worker uses PostgreSQL 17. Upgrade an existing demo with
`./scripts/dev.ps1 migrate` before starting the API and worker. The default
active-run limits are four per analyst within a workspace and sixteen per
workspace. At capacity, follow the 429 response's Retry-After header.
See the [activity permissions and recovery notes](investigations.md#boundaries-and-recovery).

## Simulated refund workflow

To test the legacy API and v1 alias against a fresh database, first
[build the console](../README.md#operator-console) and start
`./scripts/dev.ps1 demo`. Use a different rehearsal from the browser tour.
This exercise creates a direct proposal, which has no linked investigation.
It demonstrates backend replay. The console withholds approval when
comparison evidence is missing.

### 1. Inspect the pair and propose the later capture

In a second PowerShell terminal use the port printed by the demo. These
commands are for the four-payment synthetic seed only. The API checks
eligibility independently of how the client selected a candidate.

```powershell
$base = 'http://127.0.0.1:8000'
$analyst = @{ 'X-Demo-Persona' = 'analyst' }
$reviewer = @{ 'X-Demo-Persona' = 'reviewer' }
$payments = Invoke-RestMethod "$base/api/v1/payments" -Headers $analyst
$payments | Format-Table id, invoice_id, amount_cents, currency, captured_at
$pairs = @($payments | Group-Object invoice_id | Where-Object { $_.Count -eq 2 })
if ($payments.Count -ne 4 -or $pairs.Count -ne 1) { throw 'Expected the four demo captures' }
$before = Invoke-RestMethod "$base/api/v1/refunds" -Headers $reviewer
if ($before.Count -ne 0) { throw 'Start a fresh temporary demo' }
$target = $pairs[0].Group | Sort-Object captured_at | Select-Object -Last 1
$body = @{ payment_id = $target.id } | ConvertTo-Json
$proposal = Invoke-RestMethod "$base/api/v1/proposals" -Method Post -ContentType 'application/json' -Body $body -Headers $analyst
$proposal | Select-Object id, payment_id, status, version
```

Stop here to review. Confirm the proposed payment matches the later
capture on the repeated invoice, both are CAD 29.00 and the proposal
is pending. The shell represents two local demo personas. Anyone on
this machine can switch them. Keep this server on loopback.

### 2. Approve once and replay the same request

As the reviewer, run this block once. The second POST deliberately uses
the legacy alias for the same handler. It keeps the same actor, key,
proposal and expected version.

```powershell
$reviewer['Idempotency-Key'] = "demo-$([guid]::NewGuid())"
$request = @{
    Method = 'Post'
    ContentType = 'application/json'
    Headers = $reviewer
    Body = @{ expected_version = $proposal.version } | ConvertTo-Json
}
$first = Invoke-RestMethod "$base/api/v1/proposals/$($proposal.id)/approve" @request
$replay = Invoke-RestMethod "$base/refund-proposals/$($proposal.id)/approve" @request
$ledger = Invoke-RestMethod "$base/api/v1/refunds" -Headers $analyst
if ($ledger.Count -ne 1 -or !$first.id -or $first.id -ne $replay.id -or $first.id -ne $ledger[0].id) {
    throw 'Expected two matching receipts and exactly one ledger entry'
}
$ledger | Select-Object id, proposal_id, payment_id, amount_cents, currency
```

Expect one row with `2900` cents and `CAD`. If the first response is
lost, keep `$request` intact and retry the same URL with `@request`.
Running the whole block again generates a different key and the already
decided proposal will conflict. Inspect the [review actions](#review-actions)
before deciding how to recover.

The seed inserts one CAD 29 invoice with two captures and two separate CAD 29
invoices with one legitimate capture each. It is repeatable and preserves
existing proposals and refunds. It does **not** reset an approved scenario.
For a previously approved demo, `GET /refund-proposals/{id}` shows the stored
receipt. Restart the temporary demo for fresh data. The persistent setup
keeps previously approved refunds.

The backend (`ops_agent/policy.py`) considers a capture a duplicate only if it
is captured later than another captured payment on the **same invoice** with
the same full invoice amount, currency, and simulated payment-method
identifier. Both captures must be unrefunded. The backend returns
`payment_already_refunded` for a refunded target and
`original_already_refunded` for a refunded earlier match. This check also
applies to approvals of older proposals after payment corrections.
Equal timestamps are not ordered as duplicates. An invoice with
**three or more successful captures** has no unique target. The backend refuses
with reason `manual_review_multiple_captures` and creates no proposal. Refusals
return `{"detail": ..., "reason": ...}` with a stable reason code.

A payment can have at most one pending proposal (PostgreSQL partial unique
index). Repeating an eligible request returns the existing pending proposal
with HTTP 200 and `"reused": true` instead of inserting another. A new one is
HTTP 201 with `"reused": false`. Each proposal records a fingerprint of the
invoice and its payments.

## Review actions

The server resolves the reviewer from the current identity. Each action
requires `expected_version` as a positive JSON integer on both route
families. A Boolean, string or floating-point value such as `1.0` returns
HTTP 422 before a decision or replay can occur.

- `POST /refund-proposals/{id}/approve` — body `{"expected_version": n}` and an
  `Idempotency-Key` header. Locks invoice, payment and proposal, rechecks
  eligibility and the fingerprint, then commits the refund, the `approved`
  status, an audit event and the stored receipt together. The same key and
  body replays the receipt (`Idempotent-Replayed: true`). The same key with a
  different body is `409 idempotency_key_reused`. A different key cannot create
  a second refund.
- `POST /refund-proposals/{id}/reject` — body `{"expected_version": n,
  "reason": "not_a_duplicate" | "insufficient_evidence" | "customer_withdrew" |
  "other"}`. The decision and reason persist without a ledger change.
- `POST /refund-proposals/{id}/invalidate` — body `{"expected_version": n}`.
  Allowed only when the server finds the proposal stale. The stale reason is
  recorded. A proposal made before evidence fingerprints existed is always
  treated as stale (`proposal_requires_fresh_review`).
- `GET /refund-proposals/{id}` — current status, version, decision and receipt.

After a rejection or invalidation, a new proposal for the payment is created
only if current evidence qualifies. Decisions increment `version`. A stale
`expected_version` gets `409 proposal_version_mismatch`. Audit events are
append-only (a database trigger blocks UPDATE and DELETE). A database unique
constraint on the refunded payment prevents multiple full refunds.
