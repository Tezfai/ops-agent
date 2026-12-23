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
   installed digest. Defaults include `SMALL_MODEL_MAX_TOKENS=1024` and
   `LOCAL_RUN_SECONDS=180`. A reported model name alone cannot verify weights.
2. With local PostgreSQL running, run `./scripts/dev.ps1 doctor`. Look for
   `local (selected): configured`, a listed model and a matching digest
   prefix. Resolve any mismatch before selecting **Local model** in the
   persistent console. The doctor performs discovery without inference.
3. To disable, set `MODEL_PROVIDER=mock`, restart both processes and stop
   the model server if unused. Never expose a developer's Ollama port.

## Hosted inference with OpenAI

**Optional and billable.** Use the [project console](https://platform.openai.com/settings/organization/projects)
and [project access guide](https://help.openai.com/en/articles/9186755-managing-your-work-in-the-api-platform-with-projects)
for an owner-approved project. No API key belongs in CI. Charges depend
on model and usage.

1. In the persistent server configuration set `MODEL_PROVIDER=openai`,
   `OPENAI_API_KEY`, `OPENAI_MODEL` to an accessible tool-capable model
   and `ALLOW_HOSTED_CALLS=true` only after approving spend. The proposed
   default alias is `gpt-4.1-mini`. Start conservatively with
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
