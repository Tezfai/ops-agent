# Owner setup and optional integrations

[Local quick start](../README.md#operator-console) · [Operations](operations.md) · [Current status](implementation-status.md)

**No new account or key is required for the local walkthrough.** Use
`./scripts/dev.ps1 demo` for a fresh mock session. Run
`./scripts/dev.ps1 demo-check` for the automated rehearsal. Both ignore
project credentials. The regular Windows development path uses the
[persistent database](../README.md#local-postgresql-recommended-no-accounts-needed)
and separate API and worker terminals.

## Choose the smallest setup for your task

| Goal | Setup | What changes |
| --- | --- | --- |
| Explore the console | [Temporary demo](../README.md#operator-console) | Disposable database and scripted model. No credentials. |
| Keep cases after shutdown | [Persistent local setup](../README.md#persistent-development) | A named Docker volume stores cases and decisions. |
| Try a model on your machine | [Ollama](#local-model-with-ollama) | Use the persistent launcher and a loopback model endpoint. |
| Try a hosted model | [OpenAI](#hosted-inference-with-openai) | Explicit opt-in, synthetic evidence only and potential inference charges. |
| Evaluate a shared environment | [Identity setup](#shared-identity) and [release checklist](operations.md#before-any-shared-deployment) | Requires owner approval, HTTPS, dedicated database roles and a continuously running worker. |
| Check a pull request | [GitHub Actions](#github-actions) | The standard workflow uses isolated PostgreSQL and mock inference. |

[Neon](#hosted-postgresql-with-neon) is an optional database host. Using a
remote database does not host the console or start the worker. Keep the
local demo and its switchable personas off public networks.

## Where settings belong

- For optional development settings, use the ignored project `.env` on the
  server. Check `git check-ignore .env` returns `.env` and
  `git ls-files -- .env` returns nothing. If the file is absent, use
  `if (-not (Test-Path -LiteralPath .env)) { Copy-Item -LiteralPath .env.example -Destination .env }`.
  See the [template](../.env.example) for setting names. Never overwrite
  an existing file, put secrets in web settings or share them for review.
- Process values take precedence. PowerShell's persistent launcher supplies
  local database settings from ignored `.env.postgres`. Leave
  `OPS_AGENT_PG_ADMIN_PASSWORD` and `OPS_AGENT_DB_PASSWORD` unset in the shell.
  The only supported override for that generated file is `OPS_AGENT_PG_PORT`.
  The temporary launcher and verification gates create their own database. Use the
  underlying Python commands for an explicitly configured alternate database.
- The default limits are `RUN_ACTOR_LIMIT=4` and `RUN_WORKSPACE_LIMIT=16`
  active investigations per analyst and workspace respectively. At capacity,
  queuing another run returns HTTP 429 with a five-second retry interval.
- Shared deployments require separately approved hosting and access.
  Inject credentials at runtime through a server secret store. Restart the
  API and every worker together after changing a provider or identity setting.
  Stop accepting new work and let active investigations finish first.
- The verification examples below use PowerShell in the repository root.
  A successful configuration check alone does not prove a live integration.

## Local model with Ollama

**Optional.** Use a model server on the worker machine to evaluate local
inference. The [local model list](http://127.0.0.1:11434/api/tags) is
Ollama's local inspection endpoint. See the [model list documentation](https://docs.ollama.com/api/tags).
This consumes local compute, electricity, disk and download bandwidth.

1. Start a compatible loopback server with a tool-capable model. Keep it
   private. In the persistent server configuration set `MODEL_PROVIDER=local`,
   `ALLOW_HOSTED_CALLS=false`, `SMALL_MODEL_BASE_URL=http://127.0.0.1:11434/v1`,
   `SMALL_MODEL` to the installed ID, and `SMALL_MODEL_REVISION` to the
   installed digest. Defaults include `SMALL_MODEL_MAX_TOKENS=3072` and
   `LOCAL_RUN_SECONDS=180`. A reported model name alone cannot verify weights.
2. With local PostgreSQL running, run `./scripts/dev.ps1 doctor`. Look for
   `local (selected): configured`, a listed model and a matching digest
   prefix. Resolve any mismatch before selecting **Local model** in the
   persistent console. The doctor performs discovery without inference.
3. To disable, set `MODEL_PROVIDER=mock`, restart both processes and stop
   the model server if unused. Never expose a developer's Ollama port.

### Local inference results

[Current handoff](implementation-status.md#resume-here) · [API cases](#five-case-api-check) · [Configuration](#reproduce-the-setup) · [Failures](#what-failed)

**Superseded for current behavior.** These runs used protocol v2 and its
1,024-token default. See the [live benchmark](live-benchmark.md) for protocol
v3 and a repeatable command. The record below is kept as history.

These are recorded development observations. The temporary harness was
not added to CI. To compare future results, preserve the model digest,
output cap, seed, reviewer sequence and whether the model was warm.

On 24 December 2026, two separate Edge contexts exercised the analyst and
reviewer workflow at commit `99a0de3`. The API and worker used a disposable
PostgreSQL database and the installed Qwen3 model. Playwright performed
the reviewer clicks. The model had no approval tool.

| Browser case | Result | Queue to completion | Output tokens by turn |
| --- | --- | ---: | ---: |
| Four CAD 29 captures on three invoices | Proposed the later matching capture. Zero refunds before confirmation. | 55.496 s | 659 + 1,165 |
| Same account after approval | No new proposal. The original refund remained the only ledger entry. | 47.232 s | 481 + 1,036 |

The reviewer inspected the target and approved it. After reload, the
receipt matched the ledger, and the audit identified the reviewer and
proposal. Both cases together used **four local model calls**. Times
measure run creation to completion in PostgreSQL, excluding reviewer time.
One other local inference experiment started during the second browser
case. These are individual observations on a shared GPU, not a latency
benchmark or an estimate of model accuracy.

#### Five-case API check

A second disposable database exercised the same worker through the HTTP
API with the 2,048-token setting. Each case listed the four payments.
For the first three cases the test changed only the synthetic target
payment as shown, restoring the seed values before the fourth case.

| Fixture | Expected and observed outcome | Run time |
| --- | --- | ---: |
| Move later capture to a fourth invoice | No refund | 27.923 s |
| Mark later payment failed on original invoice | No refund | 33.952 s |
| Give later capture a different payment method | No refund | 40.061 s |
| Restore the matching pair | Propose the correct later capture | 40.121 s |
| Investigate again after reviewer approval | No additional proposal or refund | 38.201 s |

All five matched the expected outcomes in this single pass. Median
queue-to-completion time was **38.201 s** across ten local calls grouped
into five investigations. The reviewer submitted the same key and version
twice. Both responses matched the sole refund. The database ended with
one proposal, one refund and one replay record.

Across the browser and API checks there were seven runs and 14 local
model calls at this setting. Two scenarios overlap. These synthetic
development checks informed configuration selection. They are separate
from the archived QLoRA comparison and cannot establish general accuracy.

#### Reproduce the setup

Use the local configuration above with `SMALL_MODEL=qwen3:4b`,
`SMALL_MODEL_MAX_TOKENS=2048`, `LOCAL_RUN_SECONDS=180` and hosted calls
disabled. Check the installed digest before setting the revision.
Ollama 0.40.25 reported Q4_K_M, a 4,096-token context and 100% GPU placement
on an 8 GiB RTX 3070. The recorded model digest was
`359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7`.

Use an isolated fresh seed and follow the [tour](demo.md) selecting
**Local model** for both cases. A previously approved payment changes the
first result. Never reset saved data for a rehearsal. The recorded check
adapted the temporary launcher and browser expectations in memory for
the local provider and longer UI waits. The successful run used the
existing worker, provider protocol, prompt, 60-second per-call limit
and approval policy. Stock `demo` and `demo-check` intentionally force mock.

#### What failed

The initial 1,024-token browser attempt hit the provider timeout on the
first call. A warm retry listed payments but hit the output limit on
turn two. Neither produced a proposal. Both successful second turns
above used more than 1,024 tokens. The model was already loaded when the
2,048-token check ran, so the cap alone cannot explain the difference.

Separate exploratory tests changed request settings in memory. Sending
`reasoning_effort=none` or using a temporary native chat adapter with
thinking disabled each yielded four malformed responses in four cases.
A `/no_think` instruction with temperature zero yielded one correct
negative case and three truncated responses. None of those variants
shipped. No malformed or truncated attempt produced a refund.

## Hosted inference with OpenAI

**Optional and billable.** Use the [project console](https://platform.openai.com/settings/organization/projects)
and [project access guide](https://help.openai.com/en/articles/9186755-managing-your-work-in-the-api-platform-with-projects)
for an owner-approved project. No API key belongs in CI. Charges depend
on model and usage.

1. In the persistent server configuration set `MODEL_PROVIDER=openai`,
   `OPENAI_API_KEY`, `OPENAI_MODEL` to an accessible tool-capable model
   and `ALLOW_HOSTED_CALLS=true` only after approving spend. The proposed
   default is `gpt-6-luna`. If your `.env` still names `gpt-4.1-mini`,
   change it before that model [shuts down on 14 January 2027](https://developers.openai.com/api/docs/deprecations). Start conservatively with
   `HOSTED_DAILY_CALL_LIMIT=10` and `HOSTED_RUN_SECONDS=90` or lower limits
   appropriate to your project. These limits do not cap monetary spend.
2. Run `./scripts/dev.ps1 doctor` with the local database running. Expect
   `openai (selected): configured` and a message that the connection was
   not checked. Only with separate billing approval, a single
   `.\.venv\Scripts\python.exe scripts\check_model.py` request should print
   `Model check passed`. This smoke request is outside the worker budget.
3. The analyst must select and confirm OpenAI on the seeded synthetic
   customer. The worker reserves up to two calls for a run. Reservations
   count across workers for a rolling 24 hours including interrupted sends.
   Review [the exact data sent](investigations.md#provider-calls) first.
   Never send real tickets, personal data or credentials in a prompt.
4. Disable with `ALLOW_HOSTED_CALLS=false` and `MODEL_PROVIDER=mock`,
   remove the key from the runtime, restart API and workers and revoke
   unused keys in the project. No adapter weights are uploaded.

## Hosted PostgreSQL with Neon

**Optional.** A separate database can support an approved shared demo.
Review the [Neon console](https://console.neon.tech/) and
[connection instructions](https://neon.com/docs/connect/connect-from-any-app).
Check branch expiry, storage, compute and transfer allowances before use.

1. Verify the intended synthetic development branch and endpoint still
   exist. Never substitute production. Put its direct PostgreSQL connection
   string including TLS parameters in server-side `DATABASE_URL`. Keep
   `TEST_DATABASE_URL` reserved for a different disposable local database.
   Leave `OPS_AGENT_TEST_USE_DEV_DATABASE` unset. Never point verification,
   training, seeding or recovery commands at shared data.
2. With explicit authorization for a remote read, run
   `.\.venv\Scripts\python.exe -B -m ops_agent.doctor --connect-remote`.
   Expect `DATABASE_URL target: remote`, `connected: yes` and matching
   revision and head `0008_runtime_health` on an initialized database.
   A missing or older revision requires the migration owner to review
   the backup and [deployment checklist](operations.md#before-any-shared-deployment).
3. To disable, stop clients, revert to the local launcher and revoke
   unused access. Preserve the remote branch for the owner's retention
   decision. These steps do not delete data.

## Shared identity

**Optional for local work. Required before shared access.** Use a confidential
OIDC client on an approved identity service. For Keycloak, open your
deployment's `https://<identity-host>/admin/` or follow the
[Keycloak Admin Console guide](https://www.keycloak.org/getting-started/getting-started-docker).
Hosting, identity subscriptions, TLS and operations can incur costs.

1. Register authorization code flow, `openid`, S256 PKCE, `form_post`,
   `client_secret_basic` and RS256 ID tokens. Enable HTTPS discovery and
   signing-key access. Register only the exact public HTTPS origin plus
   `/auth/callback`. Preserve the public host and scheme behind the trusted
   TLS ingress. Keep `--no-proxy-headers` on the [server](../Dockerfile).
   For a private HTTP hop, set `TRUSTED_PROXY_IPS` on the shared API to
   the exact socket peers and configure ingress to replace the scheme
   header. Follow the [ingress checks](operations.md#production-hardening-on-2026-12-22).
   Leave this setting empty with direct TLS and for local work.
2. Set `APP_ENV=shared`, `AUTH_MODE=oidc`, `OIDC_ISSUER` (exact issuer),
   `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`, `OIDC_REDIRECT_URI` and a shared
   `SESSION_SECRET` generated from at least 32 random bytes. Supply
   a different `DATABASE_URL` for the API and worker on the same database.
   Keep `MODEL_PROVIDER=mock` and `ALLOW_HOSTED_CALLS=false` on both.
   Use the same server secret store across instances. Rotating the session
   secret invalidates existing handles.
3. Back up first. Have the migration owner apply `0008_runtime_health`,
   review the [generated grants](operations.md#production-hardening-on-2026-12-22)
   for two dedicated non-owner roles and provision a synthetic workspace.
   An administrator grants one role per user and workspace in
   `memberships` using the exact
   issuer and subject claims. Use different users for analyst and reviewer.
   There is no automatic enrollment. Ask the database owner to verify
   [row lock permissions](operations.md#database-role-check) for each runtime
   identity. The API needs locks on memberships, login sessions, customers,
   invoices and payments. The worker also locks membership and payment
   evidence. Test that neither identity can edit memberships or alter
   source payment data. Keep schema ownership with the migration role.
4. In the configured server environment run
   `.\.venv\Scripts\python.exe -B -m ops_agent.doctor --no-network`.
   Expect `APP_ENV=shared, AUTH_MODE=oidc`, no blockers and an unverified
   database connection. Start the private worker before routing traffic.
   Verify `/health/worker` and `/health/ready` both return 200 and test
   the worker alert path. Then verify the real login in an approved HTTPS
   environment. The console should return to `/console/` with the correct
   workspace and no demo selector. A direct `/auth/login?workspace=WORKSPACE_ID`
   flow returns to `/api/v1/me`. Do not capture session or CSRF values.
5. Check denied cross-workspace access, self-review refusal, CSRF and
   membership removal. A successful same-origin `POST /auth/logout` with
   the session's `X-CSRF-Token` header returns 204. App logout revokes the app session.
   The identity provider can retain its own session. The app session lasts
   at most one hour or until token expiry. Remove membership and revoke
   stored login sessions for immediate offboarding.
6. To disable shared access, close ingress, stop the shared processes,
   revoke app sessions and disable the identity client. Return to
   `APP_ENV=local` and `AUTH_MODE=local_demo` only on isolated loopback.

## GitHub Actions

**Optional for local work.** The [repository settings](https://github.com/Tezfai/ops-agent/settings/actions)
control [workflow permissions](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/enabling-features-for-your-repository/managing-github-actions-settings-for-a-repository).
Review the account's hosted minutes and spending controls before use.

1. After review and owner publication, allow the pinned actions in
   [Backend verification](../.github/workflows/backend.yml). It requests
   `contents: read`. No repository secrets, database settings or inference
   keys are required. The runner sets its own temporary database environment.
2. Run `./scripts/dev.ps1 verify` locally. Expect lint, the selected suite
   and both three-scenario runs to pass. Confirm an actual hosted run on
   the [Actions page](https://github.com/Tezfai/ops-agent/actions/workflows/backend.yml)
   after publication. Check the browser, demo and recovery steps there too.
3. Manual dispatch offers `training_utilities` off by default. The separate
   job sets `HF_HUB_OFFLINE=1` and `PYTHON_DOTENV_DISABLED=1`. It uses
   no model weights or hosted inference. Leave it unchecked to skip it.
   Disable the workflow from Actions to stop future automatic runs.

## Monitoring and model artifacts

**No external service is wired for either.** Local operational events and
the database metrics need no collector account, API key or dashboard.
Use `./scripts/dev.ps1 metrics` on a running persistent demo. Expect JSON
including queue depth and `ledger_inconsistencies`. See the
[operator guide](operations.md#read-the-signals). Stop reading the stream
to end monitoring. There is no tracing exporter or telemetry destination
to disable. Any export would require a separate data and cost review.

The console reads the [portable archive](../data/evaluations/qlora-v1.1.json)
and two development reports. The [offline diagnostic](evaluation.md#reproduce-the-checks-offline)
does not require an API token or model download. No model-hub integration,
adapter publishing, hosted app or training run is required. Each would
need a separate decision.
