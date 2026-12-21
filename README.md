# ops-agent

Investigate synthetic duplicate charges and send eligible proposals to a
separate human reviewer. The local API and investigation worker use PostgreSQL.
Only an authorized backend review can write a simulated refund. No payment
processor is connected.

Start with the [project plan](OPS_AGENT_BUILD_GUIDE.md), [current checkpoint](docs/implementation-status.md)
and [working agreement](AGENTS.md). The plan describes the target product.
The checkpoint records what is implemented and what still needs verification.

~~~mermaid
flowchart LR
    Analyst -->|Open case, queue run| API[FastAPI]
    API -->|Read only| Reports[Verified synthetic reports]
    API --> DB[(PostgreSQL)]
    Worker -->|Claim, save progress| DB
    Worker --> Mock[Scripted model by default]
    Worker -.-> Local[Optional loopback model]
    Worker -.-> Hosted[Opt-in OpenAI]
    Worker --> Gateway[Evidence and proposal tools]
    Gateway --> Policy[Backend eligibility]
    Policy --> DB
    Reviewer -->|Separate decision| Review[Review endpoint]
    Review --> Policy
    Review -->|One simulated refund on approval| DB
~~~

## Backend verification

After local setup, run `./scripts/dev.ps1 verify` with Docker Desktop running.
This uses the same [test selection](scripts/verify_backend.py) as the
[GitHub Actions workflow](.github/workflows/backend.yml). The local command
uses the installed environment and disposable schemas in ops_agent_test.
The workflow runs on pull requests, pushes to main and manual dispatch.
It uses Python 3.13.5, [dependency constraints](.github/backend-constraints.txt)
and a fresh PostgreSQL 17 container on loopback. No GitHub secrets, Neon,
model credentials or GPU are needed.

The eight selected modules exercise migrations, database integration,
authentication, simulated providers, synthetic dataset replay and the
portable evaluation catalog. Unset
`PYTEST_ADDOPTS` before verification. The gate rejects inherited options,
skips, deselections, missing or empty modules and incomplete execution.
Use `dev.ps1 test -PytestArgs` with explicit safe paths for focused tests
instead. Plain and mock-agent
scenarios run afterward. Training and reserved benchmarks stay excluded.
When changing dependencies, update the constraints and check a fresh Linux run.

## Operator console

![Case queue with synthetic data](docs/images/queue.webp)

Use Node 22.19 and npm alongside the Python and Docker setup below.
From a fresh checkout, run these commands from the project root.

```powershell
./scripts/dev.ps1 setup
npm.cmd --prefix web ci
npm.cmd --prefix web run build
./scripts/dev.ps1 start
```

In a second terminal run `./scripts/dev.ps1 worker`. On an initialized
machine with dependencies installed, just rebuild after UI edits and restart
the API. Open [the console](http://127.0.0.1:8000/console/). FastAPI mounts
the build at startup. See the [operator walkthrough](docs/investigations.md).
For development `npm.cmd --prefix web run dev` proxies API and authentication
requests to the loopback API. Use the built same-origin app for shared mode.

The console shows the default provider for new investigations. Open a case
to see the run's own source, requested model, last reported model, prompt
version and initiating analyst. A queued run has no observed model yet.
If a run ends without a valid report, the panel says **Not reported**.
The default `mock` path needs no inference key. An analyst can also select
the [configured provider](#investigation-providers). Expand **Model calls**
for latency, finish status and available usage. Unknown token counts stay
unknown, including when a response was interrupted.

Run `./scripts/dev.ps1 browser` on Windows with Edge installed for TypeScript,
Vite and Playwright. The build also checks type-only nullable response
assertions in `web/api.ts`. The harness uses temporary schemas, a temporary HTTP
server and the real worker. Seven scripted workflows include overlapping
approvals, a lost approval response, keyboard focus and simulated shared
sessions. An eighth uses the local adapter with an in-memory HTTP response
through approval and receipt reload. Two browser tests use synthetic API
responses to check attribution, missing reports and hosted opt-in. Another
checks the evaluation API, report selection, paired outcomes, missing data
and recovery across desktop and mobile layouts.
The harness also runs focused tests that delay JSON
after the response headers arrive.
Run just those tests without Docker or a browser using
`npm.cmd --prefix web test -- response-body.spec.js --workers=1`.

In shared mode, retry unconfirmed sign-out before leaving the device. After
access revocation, choose End original session if offered. After a reload,
sign in to the workspace again. Returning to a shared tab closes open
confirmations and checks access again. If target evidence is missing, ask
an analyst to investigate before approving. A temporary linked evidence
outage withholds approval but preserves separately authorized rejection
and invalidation. CI installs Chromium on Linux. Neither browser
path needs a hosted provider. Local test screenshots are ignored under
web/preview. The two selected documentation images contain synthetic data.

### Evaluation catalog

Open [Evaluations](http://127.0.0.1:8000/console/#evaluations) in the
console. Analysts, reviewers and auditors can inspect archived outcomes
without a GPU, a model key or private pilot files. The dark glass layout
uses a bundled WebP illustration and local typography. Report data comes
from the authorized API. No model runs when the page opens.

**Matched validation** compares 20 case pairs. The QLoRA adapter improved
15 negative outcomes and missed all five eligible duplicates. Both arms
scored 50% when each group carried equal weight. **Development** keeps the
two 12-case Ollama runs and the missing hosted report separate.

See the [diagnostic and reproduction steps](docs/evaluation.md). From the
project root, run `.\.venv\Scripts\python.exe -B -m scripts.diagnose_qlora`
for the read-only audit. The original comparison, tokenizer and adapter
remain ignored. The [sanitized archive](data/evaluations/qlora-v1.1.json)
is required along with both tracked `small-dev` JSON files. Keep these
paths intact when distributing a checkout.

## Setup (Windows PowerShell)

From the project directory, using Python 3.10 or later:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[test]'
```

### Local PostgreSQL (recommended, no accounts needed)

With Docker Desktop running, `scripts\dev.ps1` runs a pinned PostgreSQL 17
container bound to `127.0.0.1:55432`, with a demo database (`ops_agent`) and a
separate disposable test database (`ops_agent_test`):

```powershell
.\scripts\dev.ps1 setup    # venv + deps, start PostgreSQL, migrate, seed
.\scripts\dev.ps1 start    # API on http://127.0.0.1:8000 (Ctrl+C to stop); does not reseed
.\scripts\dev.ps1 worker   # separate terminal, mock by default
.\scripts\dev.ps1 test -PytestArgs tests/test_integration.py   # isolated local schemas
.\scripts\dev.ps1 doctor   # configuration and service status, no secrets shown
.\scripts\dev.ps1 stop     # stop PostgreSQL; data is kept
```

The script generates local-only credentials in the ignored `.env.postgres` and
points `DATABASE_URL`/`TEST_DATABASE_URL` at the container only for the
commands it launches; it never reads or edits `.env`. `reset-demo` deletes the
local data volume after you type its name. Health endpoints:
`GET /health/live` (process only) and `GET /health/ready` (database reachable
and schema at the migration head).

The Neon instructions below remain an alternative for a hosted database.

The local `.env` is ignored by Git. If it does not exist, first verify that
`git check-ignore .env` reports `.env`, then create it:

```powershell
git check-ignore .env
Copy-Item .env.example .env
```

Do not overwrite an existing `.env` or paste credentials into chat.

1. In the [Neon console](https://console.neon.tech/), create an `ops-agent`
   project and a disposable `dev` branch. Under **Connect**, select `dev` and
   copy its **direct** PostgreSQL URL, including SSL parameters, into
   `DATABASE_URL` in `.env`.
2. In [OpenAI Platform](https://platform.openai.com/settings/organization/projects),
   create or select an API project with access to the model. Create a project
   API key and put it in `OPENAI_API_KEY` in `.env`.
3. `OPENAI_MODEL` defaults to `gpt-4.1-mini`. If unavailable to your project,
   set it in `.env` to a supported tool-capable model accessible to that
   project. If reusing an Azure deployment instead, the configuration and
   model check must be adapted for Azure rather than requiring an OpenAI key.

Existing process environment variables take precedence over `.env`. Set
`ALLOW_HOSTED_CALLS=true` only when deliberately authorizing billable calls.
The optional OpenAI smoke check makes one small request. The CLI smoke test,
hosted agent and live benchmark commands all require this flag and a key.

## Smoke checks

Before running the checks, verify `.env` is ignored and not tracked, and that
`.env.example` is not ignored:

```powershell
git check-ignore .env
git ls-files --error-unmatch .env
git check-ignore .env.example
```

The first command should print `.env`. The last two should exit nonzero: a
successful `git ls-files` means the secret file is tracked and must be dealt
with before proceeding; a successful `git check-ignore .env.example` means
the template is ignored.

Run each check independently:

```powershell
.\.venv\Scripts\python.exe scripts\check_db.py
.\.venv\Scripts\python.exe scripts\check_model.py
```

The database check executes only `SELECT 1`; it does not create or modify
tables. The model check verifies a response without printing its contents.
Both checks avoid printing credentials or raw service error messages.

## Identity and workspace permissions

Local development needs no identity account or key. `APP_ENV=local` and
`AUTH_MODE=local_demo` are the defaults. Send `X-Demo-Persona: analyst`,
`reviewer` or `auditor` **on each request** to the loopback API. These
fixed personas can see only the seeded customer in `local-demo`. This is
not authentication: do not proxy or publish the local demo. The local
agent uses the limited `worker` persona and has no review tool.

`GET /api/v1/me` returns the actor ID, role, workspace, capabilities,
simulation label and (shared mode only) a CSRF token. Health checks remain
public. Each legacy path below uses the **same handler** as its v1 route.

| Operation | Legacy | v1 | Permission |
|---|---|---|---|
| GET | `/payments` | `/api/v1/payments` | Analyst, reviewer, local worker |
| GET list or `/{id}` | `/refund-proposals` | `/api/v1/proposals` | Analyst, reviewer; auditor sees terminal history only |
| GET | `/refunds` | `/api/v1/refunds` | Analyst, reviewer, auditor |
| POST | `/refund-proposals` | `/api/v1/proposals` | Analyst or local worker |
| POST `/{id}/approve`, `/reject` or `/invalidate` | `/refund-proposals` | `/api/v1/proposals` | Reviewer only |

Missing identity returns 401, denied capability or membership 403, and
inaccessible objects 404. POST bodies must be fixed length, at most 16 KiB.
Do not send actor or role fields. The original `created_by` survives proposal
reuse. A shared reviewer cannot decide their own proposal, even after changing
roles. For old pending records with an unknown initiator, invalidate and
investigate again. Already approved receipts remain in authorized history.

### Optional shared identity (owner setup, not live-verified)

1. Use a separate, TLS-protected environment and a standards-compatible OIDC
   provider, e.g. [Keycloak](https://www.keycloak.org/) (self-hosting is
   optional; hosting costs depend on your environment). Register a confidential
   web client for authorization code, `openid`, PKCE S256, `form_post`,
   `client_secret_basic`, and RS256 ID tokens. Allow only the exact
   `https://YOUR-CONSOLE-HOST/auth/callback` redirect. Discovery and JWKS must
   be available over HTTPS. Serve the API at the origin root; preserve the
   public host and scheme and trust forwarded headers only from your own
   TLS proxy. Do not use the loopback demo launcher as a shared deployment.
2. In the ignored `.env` or server secret store set `APP_ENV=shared`,
   `AUTH_MODE=oidc`, `OIDC_ISSUER` (exact issuer), `OIDC_CLIENT_ID`,
   `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI` and `SESSION_SECRET` (new random
   value from at least 32 random bytes). No secrets in browser settings.
   Incomplete configuration stops startup. Changing the session secret
   invalidates outstanding cookies.
3. After migrating, an administrator creates the workspace and grants each
   human one role per workspace via `memberships(issuer, subject, workspace_id,
   role)`. Use the provider's exact `iss` and `sub`, not email, display name,
   headers or provider roles. Allowed roles: `analyst`, `reviewer`, `auditor`.
   No automatic enrollment. Use distinct migration and runtime logins; the
   application needs SELECT on memberships, not permission to grant roles.
   Only assign synthetic customers to the workspace.
4. Visit `/auth/login?workspace=WORKSPACE_ID` on that HTTPS origin. The
   provider posts to `/auth/callback`; a successful login redirects to
   `/api/v1/me`. Check the workspace and capabilities. Send its `csrf_token`
   as `X-CSRF-Token` on same-origin mutations, including `POST /auth/logout`
   (204). The secure HTTP-only session expires at ID-token expiry or one
   hour, whichever comes first. Logout revokes the app session, not the IdP
   session. Role changes and membership removal apply to the next request,
   including approval retries. To fully offboard someone, remove membership
   and their `login_sessions` rows; disabling only the upstream account is
   not immediate app revocation.
5. To disable shared access, stop the shared service and revoke its sessions.
   Switch back to local demo settings only on an isolated loopback instance.

Migration `0004_workspace_identity` assigns only the known demo customer
to `local-demo`. Unknown customers stop the upgrade for an explicit owner
mapping, never automatic exposure. Keep a pre-upgrade backup: downgrade is
refused if it would discard identity data. Restore that backup to a separate
database and verify counts before switching back.

## Investigation providers

For an existing local installation stop both API and worker, back up the
demo database and run `./scripts/dev.ps1 migrate` to apply **0007**. Rebuild
with `npm.cmd --prefix web run build`. Restart the API and worker with matching
settings. Keep the same configuration on every worker. The console never
accepts a model name, key or service URL as input.

| Use | Server configuration | What the analyst sees |
| --- | --- | --- |
| Scripted demo | `MODEL_PROVIDER=mock` and `ALLOW_HOSTED_CALLS=false` are the defaults. | Simulation is always selectable. No network inference. |
| Local inference | Set `MODEL_PROVIDER=local`, `SMALL_MODEL`, `SMALL_MODEL_REVISION` and a loopback HTTP `SMALL_MODEL_BASE_URL` ending in the API base path, e.g. `http://127.0.0.1:11434/v1`. | Local model and simulation. Check the installed revision with `./scripts/dev.ps1 doctor`. |
| Billable hosted inference | Set `MODEL_PROVIDER=openai`, `OPENAI_API_KEY`, `OPENAI_MODEL` and `ALLOW_HOSTED_CALLS=true` in the ignored server configuration. | OpenAI requires explicit selection and confirmation on the seeded synthetic account. Simulation remains available. |

Use synthetic data only. The durable adapters send a fixed investigation
request followed by scoped payment facts. Free-form ticket text, session
data and raw payment methods stay out of the model input. An unavailable
selection fails explicitly. No worker automatically switches providers.
The local service runs on the worker host. Keep the worker on that host
when PostgreSQL runs in Docker. Redirects and environment proxies are off.

Run `./scripts/dev.ps1 doctor` to check the selected configuration without
inference. Expect **mock (selected)** for the default demo. Local discovery
can report a listed model and an Ollama digest prefix. The doctor never
contacts OpenAI. For local setup use the model server on your machine.
Hosted credentials are managed in the [OpenAI project settings](https://platform.openai.com/settings/organization/projects).
To disable optional inference, set `MODEL_PROVIDER=mock` and
`ALLOW_HOSTED_CALLS=false` and restart both processes. Existing attempts
keep their original identity and cannot switch to another model.

At most two external calls are reserved per investigation. The default
hosted limit is **10 calls in a rolling 24 hours**, shared by workers using
the same database. This limits call count. Actual charges depend on usage.
Failed or interrupted requests still count. Standalone CLI experiments
have separate bounds and do not use this database budget. See the
[provider contract and recovery rules](docs/investigations.md#provider-calls).

## Durable investigations

Follow the [PowerShell walkthrough and API contract](docs/investigations.md)
to queue a case, restart the worker or reconnect to the result. Run the
investigation worker in a separate terminal. The default demo needs no model key. The analyst
opens a case and starts a run. Only a reviewer can approve, reject or
invalidate a proposal. A blocked tool attempt is recorded as an investigation
failure, distinct from a correct no-refund result. Currency and amount
mismatches require clarification. The worker compares the listed evidence
again before a decision, proposal creation or reuse. Changed evidence
requires a fresh investigation. A linked stale pending proposal blocks
retry until a reviewer invalidates or rejects it. Multiple stale matches
require human clarification; the worker does not choose one arbitrarily.

For the review queue use `GET /api/v1/proposals?status=pending&limit=25`.
Pass `next_cursor` back as `cursor` with the same filters. Requests without
query parameters still return an array. The analyst/reviewer detail response
includes the invoice, linked case IDs, stored and current evidence versions,
`stale_reason` and server-derived `review_actions`. Pending does not mean
approvable. A refreshed target requires a fresh confirmation if it changes.
Use the separate proposal `version` for review actions. For approved history
use the nested `refund` amount and currency, not the current payment fields.
Reviewers can open **Review → Proposal history**; auditors see terminal
history only. If activity pagination returns
`409 activity_changed`, reload the timeline from the first page.

The local worker uses PostgreSQL 17. Upgrade an existing demo with
`./scripts/dev.ps1 migrate` before starting the API and worker. The default
active-run limits are four per analyst within a workspace and sixteen per
workspace. At capacity, follow the 429 response's Retry-After header.
See the [activity permissions and recovery notes](docs/investigations.md#contract-for-the-next-feature).

## Simulated refund workflow

Use the local demo database and synthetic seed. Setup preserves prior
proposals and refunds. No hosted services are needed.

```powershell
.\scripts\dev.ps1 setup
.\scripts\dev.ps1 start
```

In another PowerShell terminal:

```powershell
$analyst = @{ 'X-Demo-Persona' = 'analyst' }
$reviewer = @{ 'X-Demo-Persona' = 'reviewer' }
Invoke-RestMethod http://127.0.0.1:8000/api/v1/me -Headers $analyst
$payments = Invoke-RestMethod http://127.0.0.1:8000/payments -Headers $analyst
$payments | Format-Table id, invoice_id, amount_cents, currency, captured_at
$duplicate = @($payments | Group-Object invoice_id | Where-Object { $_.Count -eq 2 } | ForEach-Object { $_.Group | Sort-Object captured_at | Select-Object -Last 1 })[0]
$body = @{ payment_id = $duplicate.id } | ConvertTo-Json
$proposal = Invoke-RestMethod http://127.0.0.1:8000/refund-proposals -Method Post -ContentType 'application/json' -Body $body -Headers $analyst
Invoke-RestMethod http://127.0.0.1:8000/refunds -Headers $reviewer
$review = @{ expected_version = $proposal.version } | ConvertTo-Json
$reviewer['Idempotency-Key'] = "demo-$([guid]::NewGuid())"
$refund = Invoke-RestMethod "http://127.0.0.1:8000/refund-proposals/$($proposal.id)/approve" -Method Post -ContentType 'application/json' -Body $review -Headers $reviewer
$refund
Invoke-RestMethod "http://127.0.0.1:8000/api/v1/proposals/$($proposal.id)/approve" -Method Post -ContentType 'application/json' -Body $review -Headers $reviewer
Invoke-RestMethod "http://127.0.0.1:8000/refund-proposals/$($proposal.id)" -Headers $analyst
Invoke-RestMethod http://127.0.0.1:8000/refunds -Headers $analyst
```

The empty list before approval and single CAD 2900-cent refund after approval
demonstrate the workflow. Repeating the approval with the same
`Idempotency-Key` and body returns the same receipt. `GET /payments`,
`GET /refund-proposals`, and `GET /refunds` expose only the fixed demo customer.
This is a local simulation: the reviewer is the server-side local demo persona
(`AUTH_MODE=local_demo`, loopback only), which is not authentication, and there
is no real payment integration. Do not expose the server to untrusted networks.

The seed inserts one CAD 29 invoice with two captures and two separate CAD 29
invoices with one legitimate capture each. It is repeatable and preserves
existing proposals and refunds; it does **not** reset an approved scenario.
For a previously approved demo, `GET /refund-proposals/{id}` shows the stored
receipt, or use `.\scripts\dev.ps1 reset-demo` and `setup` for fresh data.

The backend (`ops_agent/policy.py`) considers a capture a duplicate only if it
is captured later than another captured payment on the **same invoice** with
the same full invoice amount, currency, and simulated payment-method
identifier. Equal timestamps are not ordered as duplicates. An invoice with
**three or more successful captures** has no unique target: the backend refuses
with reason `manual_review_multiple_captures` and creates no proposal. Refusals
return `{"detail": ..., "reason": ...}` with a stable reason code.

A payment can have at most one pending proposal (PostgreSQL partial unique
index). Repeating an eligible request returns the existing pending proposal
with HTTP 200 and `"reused": true` instead of inserting another; a new one is
HTTP 201 with `"reused": false`. Each proposal records a fingerprint of the
invoice and its payments.

Review actions (human reviewer only; actor resolved by the server, never from
the request):

- `POST /refund-proposals/{id}/approve` — body `{"expected_version": n}` and an
  `Idempotency-Key` header. Locks invoice, payment and proposal, rechecks
  eligibility and the fingerprint, then commits the refund, the `approved`
  status, an audit event and the stored receipt together. The same key and
  body replays the receipt (`Idempotent-Replayed: true`); the same key with a
  different body is `409 idempotency_key_reused`. A different key cannot create
  a second refund.
- `POST /refund-proposals/{id}/reject` — body `{"expected_version": n,
  "reason": "not_a_duplicate" | "insufficient_evidence" | "customer_withdrew" |
  "other"}`. No ledger change; record and reason are kept.
- `POST /refund-proposals/{id}/invalidate` — body `{"expected_version": n}`.
  Allowed only when the server finds the proposal stale; the stale reason is
  recorded. A proposal made before evidence fingerprints existed is always
  treated as stale (`proposal_requires_fresh_review`).
- `GET /refund-proposals/{id}` — current status, version, decision and receipt.

After a rejection or invalidation, a new proposal for the payment is created
only if current evidence qualifies. Decisions increment `version`; a stale
`expected_version` gets `409 proposal_version_mismatch`. Audit events are
append-only (a database trigger blocks UPDATE and DELETE). A database unique
constraint on the refunded payment prevents multiple full refunds.

## Integration tests

Tests create and later drop a randomly named schema in the configured
database, run migration upgrade/downgrade, and exercise the API and concurrent
approvals. Set the opt-in only after confirming the database is disposable:

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
.\.venv\Scripts\python.exe -m pytest -q --tb=no tests\test_integration.py
Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE
```

The opt-in is a safety reminder, not verification of the database target.
The schema is dropped after the tests, even when a test fails; an interrupted
process may require manual cleanup of its `ops_agent_test_` schema. The tests
do not use or alter the demo data in the default schema.

## Scenario runner

After confirming the configured database is a disposable Neon `dev` branch or
separate test database, run:

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'; .\.venv\Scripts\python.exe scripts\run_scenarios.py
```

The runner uses FastAPI's in-process test client, not a running web server. It
creates and migrates a fresh randomly named PostgreSQL schema for each scenario,
seeds isolated data, drives the existing API, and checks final database state.
The three scenarios cover an approved duplicate, equal payments on separate
invoices, and an unapproved proposal. Each schema is dropped after its scenario,
including on failure; an interrupted process may leave an `ops_agent_scenario_`
schema requiring manual cleanup. Normal `public` schema data is not reset or
changed. The opt-in is a reminder, not verification of the database target.
The runner requires the test dependencies installed in the setup above.

## Hosted agent

The CLI sends its message and the results of its tools to OpenAI. **Use only
synthetic demo data and messages; never send credentials, real customer data,
or other sensitive information.** Requests can incur charges. It uses
`ALLOW_HOSTED_CALLS=true`, `OPENAI_API_KEY` and `OPENAI_MODEL` from the smoke check, makes at most four
model calls with retries disabled, and reports backend-confirmed proposals and
tool failures rather than trusting model claims. `list_payments` and
`propose_refund` are the only tools. A proposal is not an approval: even a
message saying "yes" cannot approve a refund. Approval uses the existing
`POST /refund-proposals/{id}/approve` endpoint separately.

Start the backend as above against a disposable, seeded database, then in a
second PowerShell terminal run:

```powershell
.\.venv\Scripts\python.exe scripts\agent_demo.py "Inspect the simulated payments and propose a refund for an eligible duplicate."
```

The CLI prints a tool trace and confirmed proposal IDs, amounts in cents, and
currencies. If the demo duplicate was already refunded, use fresh disposable
data instead. The demo CLI is local-only and cannot sign in to a shared backend.

Run mocked agent tests and all three agent scenarios:

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests\test_agent.py
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
.\.venv\Scripts\python.exe scripts\run_scenarios.py --agent mock
```

For a small live OpenAI test using only generated synthetic data in isolated
schemas, run:

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
.\.venv\Scripts\python.exe scripts\run_scenarios.py --agent live --scenario pending
.\.venv\Scripts\python.exe scripts\run_scenarios.py --agent live --scenario separate
Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE
```

`--scenario approved` additionally lets the test harness approve the saved
proposal through the backend endpoint after checking there are no refunds.
Each scenario uses and drops its own schema; the normal `public` data is not
modified. The model provider is isolated behind the `Model` interface in
`ops_agent/agent.py`. Frontend and fine-tuning remain later milestones.

## Versioned agent benchmark

`refund-agent-v1.0` adds 24 synthetic cases to the runner while preserving the
three smoke scenarios. Inputs and expected outcomes are separately defined in
`benchmarks/v1.py`; only the request and backend tool results are sent to the
model. Every case creates and drops a fresh migrated schema, including an
already-refunded fixture where appropriate. The grader independently checks
the decision, exact saved proposal ID/payment/amount/status, and the complete
refund state before and after the agent. A clarification must include a
question. Tool order is not graded. The agent has no approval tool.

The split is by scenario family, not a random row split:

- **development** (12 cases): basic duplicates, separate invoices, failed
  retries, and prior refunds. Use these to inspect failures and improve prompts.
- **heldout** (12 cases): mixed invoices, multiple captures, payment mismatches,
  equal timestamps, ambiguous requests, and explicitly pending proposals.
  Reserve these families for final comparison; do not use them in training,
  prompt tuning, or development model selection.

These are evaluation fixtures, not training examples. The deterministic mock
model is a harness check, not a measurement of reasoning ability. With a
disposable `dev` or test database configured and test dependencies installed:

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
.\.venv\Scripts\python.exe scripts\run_scenarios.py --benchmark development --agent mock
.\.venv\Scripts\python.exe scripts\run_scenarios.py --benchmark heldout --agent mock
.\.venv\Scripts\python.exe scripts\run_scenarios.py --benchmark development --agent live --case dup_cad_29 --case different_invoices_cad --case failed_then_success --case already_refunded_cad --report benchmark-dev.json
Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE
```

The report includes the benchmark version, split, configured model identifier,
agent configuration hash, per-case result and failure reasons, agent latency,
model-call count, and input/output tokens when reported by the provider. Latency
excludes fixture setup and teardown; missing token counts are `null`. Reports
contain synthetic case identifiers and evaluation results. Live requests incur
charges. Use `--case` repeatedly for a subset, omit it for the full split, and
use `--report` to persist a JSON result. Failed cases produce a nonzero exit.

For a final comparison after development is frozen, run the held-out split for
each provider, keeping each report separately. The default live adapter uses
`OPENAI_MODEL` and the existing OpenAI configuration. To compare a different
provider or a local small model without changing the backend or grader, supply
`--adapter package.module:factory` instead of `--agent`. The zero-argument
factory must return a fresh object with a nonempty `model` identifier and
`next_turn(history) -> ModelTurn` implementing the `Model` protocol in
`ops_agent/agent.py`; an optional `close()` is called after each case. The
adapter must follow the same tool definitions and final decision JSON contract
and should provide token counts in `ModelTurn` where available. For example:

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
.\.venv\Scripts\python.exe scripts\run_scenarios.py --benchmark heldout --adapter my_adapter:create_model --report small-heldout.json
Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE
```

`my_adapter` is an example, not an installed model. Adapters are trusted local
code; install or implement one before running that command. Set
`OPENAI_MODEL` to an accessible model to compare different OpenAI-compatible
deployments using the existing adapter. An interrupted run may leave an
`ops_agent_scenario_` schema; neither benchmark split resets `public` data.

### Untuned local small-model adapter

The adapter `ops_agent.local_model:create_model` connects to an **already
running, loopback-only**, OpenAI-compatible chat-completions server. Select and
install an untuned open-weight instruct model and a server that implements
`/v1/chat/completions`, function calling, tool-result messages and a JSON final
decision. Model compatibility has not been established until the smoke test
passes. Use only a model and server you trust; no model is downloaded or
infrastructure provisioned by this project.

Set `SMALL_MODEL` to the server's model identifier, `SMALL_MODEL_REVISION` to
the exact model release or immutable weight revision you installed, and
`SMALL_MODEL_BASE_URL` to the server's local API base. The revision is
user-supplied metadata, not verified against the model weights. The endpoint
must use HTTP on `127.0.0.1`, `localhost`, or `::1`, without credentials or
query parameters. The adapter sends a placeholder API key only to the local
server, disables proxy environment configuration and retries, and uses a
30-second timeout. The per-call response limit defaults to 500 tokens; set
`SMALL_MODEL_MAX_TOKENS` to a positive integer to override it. Reports record
the configured limit.
Optionally set `SMALL_MODEL_REASONING_EFFORT=none` to send
`reasoning_effort: "none"` to a compatible local server; when unset, the field
is omitted. The setting is recorded in benchmark reports. A successful response
does not prove that the server honored the field.
To test structured final output separately, set `SMALL_MODEL_DECISION_SCHEMA=1`;
after a tool result the adapter requests the benchmark's decision JSON schema,
while keeping tools available. This opt-in changes the decoding format and is
recorded in benchmark reports; it is not directly comparable to prompt-only
runs. When unset, no response format is requested.

The local adapter sends the same system instructions, tool descriptions and
argument schemas as the hosted model. The hosted Responses API requests strict
JSON schema output, while this chat adapter relies on the shared prompt for
JSON (no structured-output enforcement); the report records this adapter
difference. Other server-side defaults, quantization and sampling settings are
determined by your server and should be recorded with your comparison. The
exact immutable version behind a hosted model alias is not guaranteed by the
alias alone. New reports record model identifiers returned by each provider
when available; a server-reported identifier is not proof of the weights.

After confirming the database is disposable, set the three values locally
(replace the placeholders) and run the tool smoke case before the full
development split:

```powershell
$env:SMALL_MODEL_BASE_URL = 'http://127.0.0.1:8080/v1'
$env:SMALL_MODEL = '<server-model-id>'
$env:SMALL_MODEL_REVISION = '<exact-model-release-or-weight-revision>'
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
.\.venv\Scripts\python.exe scripts\run_scenarios.py --benchmark development --adapter ops_agent.local_model:create_model --case different_invoices_cad --require-list-payments --report small-smoke.json
if ($LASTEXITCODE -eq 0) { .\.venv\Scripts\python.exe scripts\run_scenarios.py --benchmark development --adapter ops_agent.local_model:create_model --report small-dev.json }
Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE
```

The smoke check requires a successful `list_payments` call and the correct
decision for those payment records; it does not prove how the model reasoned.
The benchmark grader remains the same. Reports separate decision-format,
tool, business-outcome and model failures. They also record the supplied model
revision and adapter settings, but not the endpoint or credentials. Keep
held-out cases untouched until the final comparison.

## Synthetic supervised demonstrations

`scripts/generate_sft_dataset.py` generates and replays
`synthetic-refund-sft-v1.0`, without calling a model or starting training.
Each JSONL record contains synthetic metadata, the available tool definitions,
and system, user, assistant tool-call, actual tool-result, and final decision
messages. The gateway calls the existing backend. Replay checks the saved
proposal, its payment, amount, currency and pending status against PostgreSQL,
and verifies that the complete refund state does not change. Prior-refund
examples start with one historical refund; no new refund is executed.

The split is by underlying template, not by individual variant: the training
split covers eligible duplicates and failed retries; validation covers equal
payments on separate invoices and previously refunded duplicates. This avoids
near-identical layouts across splits but means validation does not cover every
training family. Ambiguous requests and other held-out benchmark families are
excluded from both splits, so there are no clarification demonstrations. Both
benchmark splits remain evaluation-only. The seed fixes synthetic inputs and
IDs, but backend-generated proposal IDs change on each run.

Confirm `DATABASE_URL` (including any overriding process variable) points to
the disposable Neon `dev` branch or a separate disposable test database.
The generator creates and removes an isolated migrated schema; it resets only
that schema between traces and does not reset normal `public` data. A crash
could leave an isolated schema behind. Output files are never overwritten.
To regenerate, choose a fresh output directory:

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
try {
    .\.venv\Scripts\python.exe scripts\generate_sft_dataset.py --seed 20261121 --output data\synthetic-refund-sft-v1.0-rerun
} finally {
    Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE -ErrorAction SilentlyContinue
}
```

The output includes training and validation JSONL files and a summary with
accepted/rejected counts and reasons. A nonzero exit indicates rejection or
generation failure; inspect the summary before using a partial dataset. Future
benchmark reports record the structurally validated decision enum and tool
sequence, not model thinking; the existing database grader remains unchanged.

### Balanced v1.1 dataset

`synthetic-refund-sft-v1.1` provides five cases from each of four allowed
families in each split: eligible duplicate, separate invoices, failed retry,
and already refunded. Each split has five `propose` and fifteen `no_refund`
decisions. Split-specific templates are assigned before variants are generated.
Training identifies the duplicate by capture order, the separate payments by
invoice IDs, and explicitly discloses a failure or previous refund. Validation
identifies payments by ID and requires the tool results to reveal the failure,
previous refund, or distinct invoices. These differences do not by themselves
prove semantic independence. Clarification and reserved benchmark families are
excluded. No benchmark examples are read by this generator.

The generator uses the existing gateway and replays each saved demonstration
against an isolated schema. It compares pre/post proposals and refunds; the
prior-refund family starts with a historical refund. After writing, it audits
the JSONL for family and decision balance, tool/result pairing, expected fields,
configured credentials, and normalized cross-split copies. Grading metadata is
kept in record metadata, not model messages. A failed replay or export audit
causes a nonzero exit; do not use that output as a validated dataset.

Confirm the effective `DATABASE_URL` is the disposable Neon `dev` branch or a
separate disposable test database before running:

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
try {
    .\.venv\Scripts\python.exe scripts\generate_sft_v11.py --seed 20261121 --output data\synthetic-refund-sft-v1.1-rerun
} finally {
    Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE -ErrorAction SilentlyContinue
}
```

Choose a directory that does not exist: the generator refuses to overwrite an
existing directory. With the same seed, scenario IDs, payment and invoice
IDs, amounts, currency, dates, and requests are reproducible; proposal IDs are
created by the backend and differ across runs. Schema names are also random and
are not exported. A crash may leave an isolated schema.

### Frozen Qwen3-4B LoRA pilot

The pilot configuration is frozen in `training/pilot_config.json`. It pins
`Qwen/Qwen3-4B` and its tokenizer to upstream revision
`1cfa9a7208912126459214e8b04321603b3df60c`, not the separate Ollama serving
artifact revision. The configuration also pins the two v1.1 export hashes,
seed, LoRA settings, training settings, and greedy inference token cap.
The pilot refuses changed exports or an existing output directory.

An earlier dataset task ran `tests/test_benchmark.py`, which imported and
accessed held-out benchmark definitions. That was a boundary violation, not
a held-out model evaluation. This pilot must not import benchmark modules,
run that test, or collect the full test suite. Its explicitly named training
tests use synthetic mini-fixtures.

For this unquantized BF16 configuration, use an NVIDIA CUDA GPU with BF16
support and at least 20 GiB **free** VRAM; more may be necessary. The current
8 GiB GPU does not satisfy this configuration. No paid resources are
provisioned. Create a separate Python 3.11 environment and install dependencies
on the suitable GPU machine (the CUDA wheel index below is for CUDA 12.4):

```powershell
py -3.11 -m venv .venv-sft
.\.venv-sft\Scripts\python.exe -m pip install 'torch==2.6.0' --index-url https://download.pytorch.org/whl/cu124
.\.venv-sft\Scripts\python.exe -m pip install -r training\requirements.txt -e '.[test]'
.\.venv-sft\Scripts\python.exe -m training.pilot inspect
.\.venv-sft\Scripts\python.exe -m pytest -q tests\test_training_pilot.py
```

`inspect` downloads tokenizer files only, not model weights. It renders all
training traces with the pinned chat template and reports supervised tokens
for one positive and one negative example. Each assistant turn is a separate
teacher-forced example: prior system, user, and tool-result tokens are masked;
assistant tool calls and final decisions are supervised. Padding is masked.
Overlong examples fail rather than truncate. The example context includes
tools and messages only, never export grading metadata.

After confirming the effective database URL points to a disposable development
or test database, run the prepared pilot:

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
try {
    .\.venv-sft\Scripts\python.exe -m training.pilot all --output pilot-runs\qwen3-4b-v1.1
} finally {
    Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE -ErrorAction SilentlyContinue
}
```

This downloads the pinned base weights, trains only on the 20 training
records, saves the adapter separately, and evaluates the base (adapter
disabled) then the tuned model with the same deterministic Transformers
backend, chat template, tools, BF16 precision, and decoding settings.
Evaluation seeds an isolated schema per case state and feeds only its initial
user request to the model. The JSON comparison reports outcomes, errors,
regressions, and newly executed refunds; no approval endpoint is called.
Do not use the historical Ollama benchmark as a matched baseline. This is a
small validation set, not evidence of general improvement.

### RTX 3070 4-bit pilot

The separate `training/qlora_config.json` retains the pinned BF16 pilot's
checkpoint, dataset hashes, seed, LoRA hyperparameters, epochs, learning rate,
and completion cap. It uses NF4 double quantization, FP16 compute, frozen
4-bit weights, LoRA-only training, microbatch 1, gradient accumulation 4,
effective batch size 4 assistant turns, gradient checkpointing, and paged
8-bit AdamW. It trains the existing 45 assistant turns from 20 traces.
The evaluation uses the same quantized base with its adapter disabled/enabled
and reuses the existing agent and state grader. Output settings record installed
versions and GPU. No approval tool or endpoint is used.

On Windows with a CUDA-compatible NVIDIA driver, the exact setup and commands:

```powershell
py -3.11 -m venv .venv-qlora
.\.venv-qlora\Scripts\python.exe -m pip install 'torch==2.6.0' --index-url https://download.pytorch.org/whl/cu124
.\.venv-qlora\Scripts\python.exe -m pip install -r training\requirements-qlora.txt -e '.[test]'
.\.venv-qlora\Scripts\python.exe -m training.check_4bit
.\.venv-qlora\Scripts\python.exe -m pytest -q tests\test_training_pilot.py
```

Confirm the effective database URL is a disposable dev/test database before
the full pilot. Set its opt-in only for that command:

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
try {
    .\.venv-qlora\Scripts\python.exe -m training.qlora --output pilot-runs\qwen3-4b-qlora-v1.1-rerun
} finally {
    Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE -ErrorAction SilentlyContinue
}
```

The output directory must not exist. Before training, the runner resets a
fresh adapter after a longest-training-turn optimizer step and separately
forces 1,024 generated tokens from a synthetic tool-response context. It records
preflight peak memory and stops on failure. Even a passing preflight does not
guarantee sufficient VRAM throughout training or evaluation when GPU memory is
shared. `failure.json` records a failed stage without connection details.
