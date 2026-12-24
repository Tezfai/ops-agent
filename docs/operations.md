# Operations and recovery

[Setup](../README.md) · [Demo](demo.md) · [Owner checklist](owner-setup.md) · [Checkpoint](implementation-status.md)

Use only synthetic data. The checks use a mock model and temporary local
PostgreSQL. No payment service, Neon account, OIDC tenant, model credentials
or GPU is needed. The image is for verification. No deployment was made.

## Start with the symptom

| Observation | First check | Next action |
| --- | --- | --- |
| UI loads but a case stays queued | `GET /health/worker` | Check the [worker reason](#monitor-the-worker-separately) and the original run ID before retrying. |
| Readiness is 503 but liveness is 200 | Read `reason` on `/health/ready` | Check the [probe contract](api.md#health-probes), migration head and [role grants](#migrate-and-verify-two-service-accounts). |
| Login fails behind a proxy | Compare the registered HTTPS host with the upstream Host and the actual socket peer | Follow [ingress setup](#configure-one-public-origin). Keep Uvicorn proxy processing disabled. |
| Approval response disappeared | Read the proposal and nested refund with the same authorized account | [Replay the original request](api.md#simulated-refund-workflow) using the original key and version. |
| A receipt and ledger disagree | Check `ledger_inconsistencies` and preserve the audit IDs | Stop approvals and follow [the reconciliation guidance](#read-the-signals). |

For a first visit, use the [interactive demo](../README.md#operator-console).
For release review, start with the [current shared-mode contract](#production-hardening-on-2026-12-22).
The [historical baseline report](#production-check-on-2026-12-22) describes the
failures that motivated those changes.

## Run the gates

Start at the repository root with Docker running Linux containers on a local
socket or Windows named pipe. Use the local context directly, with
`DOCKER_HOST` and `BUILDX_BUILDER` unset. Use Python 3.13.5, Node 22.19.0,
npm and a fresh virtual environment for parity with [CI](../.github/workflows/backend.yml).
Dependency and image installation require registry access.

### Windows PowerShell

Use Edge. Skip creating the environment if it already exists. Refresh the
test dependencies to pick up Ruff. Setting `CI` avoids replacing local previews.

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c .github/backend-constraints.txt -e '.[test]'
.\.venv\Scripts\python.exe -m pip check
npm.cmd --prefix web ci
$env:CI = 'true'
./scripts/dev.ps1 verify
./scripts/dev.ps1 browser
./scripts/dev.ps1 demo-check
./scripts/dev.ps1 recovery
~~~

Run the commands in order and stop on a failure. For the persistent demo,
use [the local setup commands](../README.md#local-postgresql-recommended-no-accounts-needed).
If Windows reserves 55432, set `$env:OPS_AGENT_PG_PORT = '15432'` in each
demo terminal or choose another available port. Avoid changing ports while
the demo is running. No reset is required. `./scripts/dev.ps1 metrics` reads
the running demo. It does not apply migrations or start the server.
The persistent launcher checks the Docker endpoint before contacting the
engine and passes the checked context to each Docker call. The
[PowerShell regression](../tests/test_dev.ps1) uses a fake CLI to cover
remote endpoints, an explicit host override and both local transports.
It runs during `verify` on Windows and as a separate PowerShell step in CI.

For persistent PowerShell commands, unset `OPS_AGENT_PG_ADMIN_PASSWORD`
and `OPS_AGENT_DB_PASSWORD` in the calling shell. Compose and Python must
use the same generated credentials. A port override is allowed. If the
file fails validation, restore the matching original for that volume.
Never regenerate credentials over a saved installation.

The temporary launcher and gates clear inherited libpq `PG*` settings.
The persistent launcher restores them after the child command exits.
For a standalone doctor check, a service, host address override or
nonlocal host can make a database remote even when the URL looks local.
Leave remote probing disabled until the owner verifies the actual target.

### Linux

Use a local Docker engine, Bash and Chromium. The launcher regression
uses PowerShell Core (`pwsh`). The demo itself needs no PowerShell on
Linux. Playwright's OS dependencies need a prepared runner or permission
to install system packages.

~~~bash
set -euo pipefail
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -c .github/backend-constraints.txt -e '.[test]'
python -m pip check
(cd web && npm ci && npm run build && npx playwright install --with-deps chromium)
pwsh -NoProfile -File ./tests/test_dev.ps1
export CI=true
python -B -m scripts.local_checks verify
python -B -m scripts.local_checks browser
python -B -m scripts.demo --check
python -B -m scripts.recovery --build
~~~

The first three commands under `CI=true` each start a fresh, digest-pinned
PostgreSQL 17 container with temporary storage and one Docker-assigned
loopback port. A non-superuser owns `ops_agent_test`. The runner replaces
inherited application settings, disables dotenv and stops only its own
container IDs on exit. The backend and browser test harnesses also check
the URL, name and explicit opt-in. The backend gate lints Python for Ruff E9 and F errors,
runs the [explicit selection](../scripts/verify_backend.py) including migration
tests, rejects skips or partial collection, then runs plain and mock scenarios.

For an interactive Linux walkthrough after the build, run
`python -B -m scripts.demo` and open [the console](http://127.0.0.1:8000/console/).
Use `--port 8001` if needed. The equivalent Windows command is
`./scripts/dev.ps1 demo -ApiPort 8001` for port 8001. Follow the
[tour](demo.md). The API and worker use the four-capture seed. Ctrl+C
stops the session and removes its temporary container. A forced process
kill can bypass cleanup. Identify any orphan by its exact container ID
before stopping it. Never remove the named demo volume.

The rehearsal binds a free loopback port before launching Edge or Chromium.
The browser checks a per-launch identifier and verifies that the server
starts in mock mode with an empty queue, proposal list and ledger. Its
two browser contexts drive the normal UI. The browser receives no
database settings. A successful rehearsal exits after four PASS messages.

For the optional **training utilities** job, use manual workflow dispatch and
select `training_utilities`. Its equivalent in the same Linux environment is

~~~bash
export HF_HUB_OFFLINE=1 PYTHON_DOTENV_DISABLED=1
python -B -m scripts.diagnose_qlora
python -B -m pytest -q -p no:cacheprovider \
  tests/test_training_pilot.py::test_padding_is_never_supervised \
  tests/test_training_pilot.py::test_fixture_helpers_do_not_import_benchmark_modules \
  tests/test_training_pilot.py::test_grade_checks_persisted_target_and_no_new_refunds
~~~

The diagnostic checks frozen exports. On a clean checkout it reports missing
private artifacts as unavailable. This job never requests tokenizer or model
weights. It does not rerun training or score held-out cases.

### Linux persistent demo

Use a fresh Bash shell with the same virtual environment and built console.
The following setup uses the existing Compose project. Only use a trusted,
locally generated `.env.postgres`. Keep shell tracing off. Never create new
credentials for an existing volume.

~~~bash
set -euo pipefail
source .venv/bin/activate
umask 077
[[ -z ${DOCKER_HOST:-} ]] || exit 1
context=$(docker context show)
endpoint=$(docker context inspect "$context" --format '{{.Endpoints.docker.Host}}')
[[ $endpoint == unix:///* ]] || exit 1
export DOCKER_CONTEXT="$context"
unset OPS_AGENT_PG_ADMIN_PASSWORD OPS_AGENT_DB_PASSWORD
if [[ ! -e .env.postgres ]]; then
  git check-ignore -q .env.postgres
  volumes=$(docker volume ls --format '{{.Name}}')
  if grep -qx ops-agent-pgdata <<<"$volumes"; then
    echo 'Restore the original .env.postgres for this volume.' >&2
    exit 1
  fi
  (set -C
   printf 'OPS_AGENT_PG_PORT=55432\nOPS_AGENT_PG_ADMIN_PASSWORD=%s\nOPS_AGENT_DB_PASSWORD=%s\n' \
     "$(openssl rand -hex 24)" "$(openssl rand -hex 24)" > .env.postgres)
fi
docker compose --env-file .env.postgres up -d --wait --wait-timeout 90 postgres
~~~

In each fresh terminal at the project root, activate the environment
and clear inherited connection overrides before running migrations or
starting a process. Use the same port override as Compose if one is set.

~~~bash
set +x
set -euo pipefail
source .venv/bin/activate
unset PGHOST PGHOSTADDR PGSERVICE PGSERVICEFILE PGOPTIONS PGPORT PGDATABASE PGUSER PGPASSWORD PGPASSFILE
port=${OPS_AGENT_PG_PORT:-$(sed -n 's/^OPS_AGENT_PG_PORT=//p' .env.postgres | tr -d '\r')}
password=$(sed -n 's/^OPS_AGENT_DB_PASSWORD=//p' .env.postgres | tr -d '\r')
[[ $port =~ ^[1-9][0-9]{0,4}$ && $password =~ ^[0-9a-f]{48}$ ]] || exit 1
(( port <= 65535 )) || exit 1
export DATABASE_URL="postgresql://ops_agent:${password}@127.0.0.1:${port}/ops_agent"
unset password
export APP_ENV=local AUTH_MODE=local_demo MODEL_PROVIDER=mock ALLOW_HOSTED_CALLS=false PYTHON_DOTENV_DISABLED=1
~~~

On first setup run `python -m scripts.migrate`, then `python -m scripts.seed`.
Back up existing databases before upgrades. On each start run
`python -m ops_agent.doctor`, then
`python -m uvicorn ops_agent.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log`.
Run `python -m ops_agent.worker` in the other terminal. Open the
[console](http://127.0.0.1:8000/console/). Stop both foreground processes
with Ctrl+C, then use `docker compose --env-file .env.postgres stop postgres`
to preserve the volume. The Linux host commands await a native Linux run.

## Read the signals

The [live benchmark](live-benchmark.md) and [Ollama timing sample](owner-setup.md#local-inference-results) measure
`runs.finished_at - runs.created_at`. It includes queueing and worker
processing, excludes human review, and differs from individual provider
call duration and case resolution time. For a repeat, record model
residency before starting, concurrent GPU work, output cap, terminal
state and failed attempts. Keep cold starts separate from warm runs.

Use `python -B -m scripts.operations` with the intended database environment
or the Windows `metrics` command. The query runs in one read-only transaction
with a five-second statement timeout. Restrict it to operators with database
access. The aggregate spans the database and is never a tenant-facing route.

| Signal | Meaning and first check |
| --- | --- |
| `queued`, `oldest_queued_s`, `running`, `expired_leases` | An empty queue has null age. For growing age, check worker health, lease recovery and DB reachability. |
| `model_timeouts`, `timed_out_runs` | Counts of persisted provider timeouts and all timed-out runs. Check run deadlines and provider events separately. |
| `tool_failures`, `policy_blocks` | Counts of failed and policy-blocked tool steps. Review the reason before retrying. A block can be a correct decision. |
| `ledger_inconsistencies` | Checks approved proposals against refunds and stored replay receipts, including actor, payment, amount and currency. Pre-0003 approvals can lack receipts. Stop approvals and preserve evidence if nonzero. Never use a corrected payment amount to rewrite an old refund. |
| `case_latency_ms` | Case creation to the latest run's no-refund result or the approval or rejection of its linked proposal. Each resolved case counts once, including cases blocked by the same stale proposal. Includes queue and human wait. Pending and invalidated proposals do not resolve cases. Negative durations are counted in `invalid_case_times`. |

For an event window, pipe the API and worker's JSON lines into
`python -B -m scripts.operations --events`. For example, with the image's
two processes running in separate containers under Bash, use

~~~bash
{ docker logs --since 30m "$api_id" && docker logs --since 30m "$worker_id"; } |
  python -B -m scripts.operations --events
~~~

Keep the input window bounded. Exact percentiles retain its model durations
in memory. HTTP events use server-generated request IDs and route names.
Match the queue response's `X-Request-ID` to its `run_id`, then follow that
ID through worker, model, tool and completion events. Use the separate
append-only audit trail for reviewer identity and proposal targets.
Keep event streams private. No exporter or customer labels are configured.
Disable raw access logs on proxies too, especially for sign-in callbacks.

- `approval_conflicts` counts HTTP 409 responses on either approval route.
  `worker_retries` counts retry events including expired lease reclaims and
  database waits. These are event counts in the supplied window. Lost events
  and duplicate log delivery affect them. Check `ignored_lines` for malformed input.
- `model_latency_ms` measures each invocation, including failed attempts.
  The first call per provider in a worker process is cold. This classification
  says nothing about GPU cache state. Cold and warm samples stay separate.
  Both latency summaries report sample count, p50 and p95 with linear
  interpolation. Empty samples have null percentiles.

## Package and recovery

The [Dockerfile](../Dockerfile) builds the console in a separate Node stage
and installs constrained runtime wheels in a Python stage. The final image
serves the built assets and three pinned reports. The [build context](../.dockerignore)
excludes local secrets, test harnesses, Git, training files and private pilot
artifacts. API and worker run as UID/GID 10001. The default API command
uses port 8000 with proxy interpretation and access logs disabled. Use the
same image with `python -m ops_agent.worker` for the independent worker.
The shared default fails startup without OIDC configuration.

The `recovery` command builds `ops-agent:verify-f9` and tests the resolved
image ID. To repeat against that local image use `python -B -m scripts.recovery`.
The API, worker and database share an isolated loopback network with no
external interfaces, published ports or host mounts. The four local drills
use demo mode. The [shared checks](../scripts/shared_checks.py) start a
second isolated database in shared OIDC mode with synthetic memberships
and pre-verified fixture sessions. Both [recovery](../scripts/recovery_probe.py)
and [shared](../scripts/shared_probe.py) probes run over stdin. Neither
the crash hook nor the session fixture ships in the image.

### Local results on 2026-12-21

The drill migrated to `0007_run_providers`, seeded twice, checked the non-root
runtime, fetched the HTML, JS, CSS and WebP, and verified three catalog reports
with the hosted result unavailable.

| Drill | Observed result |
| --- | --- |
| Exit immediately after proposal commit | Child exited 72. The original run was running with one pending proposal. The replacement worker waited for natural 30-second lease expiry and completed with the same ID, two tool events and zero refunds. |
| Discard approval response | A reviewer sent the approval without reading its response. Same key and version returned 200 and the original receipt. Another key returned 409. One CAD 29 refund, one reviewer decision and one replay record persisted. |
| Stop PostgreSQL | Readiness returned 503 with `database_unavailable`. Liveness stayed 200. |
| Restore | Streamed a custom `pg_dump` archive in memory into `pg_restore --single-transaction --exit-on-error` in a fresh container. Readiness returned 200. Counts stayed 1 proposal and 1 refund. The proposal, full receipt, audit ID, actor, target and same-key replay matched. |

The recorded run reported one worker retry, one approval conflict and zero
ledger inconsistencies. With **one observation per bucket**, p50 and p95
were both 39,727.262 ms for the case including the crash wait, 0.012 ms
for the cold mock call and 0.029 ms for the warm mock call. These figures
verify instrumentation only. They cannot establish service latency targets.

The final Feature 10 run after the project scan passed all four drills.
Its case took 38,911.227 ms including recovery. The cold and warm mock
calls took 0.012 and 0.033 ms. There was one lease retry, one approval
conflict and no ledger inconsistency.
Again each bucket had a single sample and identical p50 and p95. The separate
fresh-install walkthrough and its limits are in the [checkpoint](implementation-status.md).

### Local repeat on 2026-12-22

All four drills passed again after the approval, worker and console changes.
The rebuilt image recovered the committed proposal, replayed the original
receipt and restored one refund with its approval record. The run recorded
one worker retry, one approval conflict and zero ledger inconsistencies.
The case took 41,287.291 ms including lease recovery. The cold and warm
mock calls took 0.012 and 0.041 ms. Each bucket had one sample, so p50 and
p95 coincide. These timings include no hosted inference.

## Production hardening on 2026-12-22

The [original check](#production-check-on-2026-12-22) exposed three
failures. The following is the current contract. A shared release still
requires [owner approval and staging evidence](#before-any-shared-deployment).

### Configure one public origin

Keep Uvicorn `--no-proxy-headers` and disable access logs. With direct TLS,
leave `TRUSTED_PROXY_IPS` empty. For TLS termination followed by private
HTTP, set it on the shared API to a comma-separated list of individual IP
addresses as seen by the API socket. Wildcards and networks are invalid.
Do not trust a shared NAT address or an upstream reachable by arbitrary
clients. Restrict the upstream to the controlled proxy at the network layer.

At ingress validate the public host, reject plain HTTP or redirect it
before forwarding, strip incoming forwarding headers and set one
`X-Forwarded-Proto: https`. Preserve the exact public `Host` including any
registered port. The [origin check](../ops_agent/actors.py) never takes
the peer or Host from a forwarded value. The browser must still pass the
existing Origin, cookie and CSRF checks. Only the three health paths can
use private HTTP directly. Block public access to these probes at ingress.

### Migrate and verify two service accounts

1. Back up and stop old writers. The migration owner upgrades the public
   schema to `0008_runtime_health`. Review locking time for the constraints
   on populated tables. Migrations never create service users.
2. Prepare two new, distinct, non-owner logins without inherited grants,
   role memberships, schema creation rights or administrative attributes.
   Keep database and schema ownership separate. From the checkout, print
   the SQL for review, substituting the actual lowercase role names.

~~~bash
python -B -m scripts.runtime_grants --api-role ops_api --worker-role ops_worker
~~~

3. The generator only prints SQL. The database owner checks and applies
   the transaction in the approved database. Ensure each login can connect
   and resolves `public` as its current schema. The script grants privileges
   without revoking old ones. Check role memberships, ownership, default
   privileges and access to unrelated objects separately.
4. Use each login only in that service's `DATABASE_URL`. Match the shared
   settings and model configuration across processes. Verify the
   [lock and write checks](#database-role-check) under each login.
   `UPDATE (lock_guard)` permits row locks on otherwise read-only data.
   A trigger rejects even a no-op edit to that column. The worker can
   insert only undecided version-one proposals and has no decision, refund
   insert, replay or session access. Never grant blanket table updates.
5. Start the worker, then check API readiness before enabling routing.
   The [privilege check](../ops_agent/runtime_access.py) rejects missing
   and excess grants on the mapped tables, schema creation privileges and
   elevated role flags. A mismatched API returns `503 database_permissions`
   on readiness. A mismatched worker exits on its reporting poll. Readiness
   controls routing only. Enforce access through grants and the private
   network even while unready.

### Monitor the worker separately

Use the service's server environment and database. Run the one-shot
command on a schedule or supervise the continuous command separately
from the worker.

~~~bash
python -B -m scripts.operations --check-worker
python -B -m scripts.operations --watch-worker
~~~

The one-shot command emits a JSON `worker_health` event and exits 0 for
`ok` or 1 for `alert`. The watcher polls every five seconds and emits
the initial state, changed reasons and recovery. Connect the exit status
or events to an operator-owned alert destination. Monitor the watcher
itself. No notification service is configured.

| 503 reason | First action |
| --- | --- |
| `worker_missing` | Confirm a successful poll in this database with matching mode, issuer, client and provider. Check startup and grants. |
| `worker_stale` | No current poll for 90 s, a future timestamp or a poll before PostgreSQL restart. Check worker logs and DB reachability. |
| `worker_lease_expired` | A running lease is overdue by at least 10 s. Check for reclaim and a single proposal before retrying. |
| `worker_backlog` | A queued job has waited at least 30 s. Check capacity, locks and provider delays. |
| `database_unavailable` | Inspect connectivity, schema and access. Keep liveness independent. |

The [worker](../ops_agent/worker.py) normally records a poll every five
seconds and refreshes progress before a bounded external turn. A failed
transaction cannot publish a poll. One healthy process can represent the
pool, so inspect the [queue and lease metrics](#read-the-signals) as well.
Local readiness remains a database and schema check. Shared readiness
includes the worker signal. `/health/worker` works in both modes.

Exclude `public.worker_heartbeats` **data** from logical backups with
`--exclude-table-data=public.worker_heartbeats`. Keep its table definition.
For other restore methods clear transient polls on the isolated target
before starting services. Recheck grants after a restore or migration
rollback. Require fresh worker progress and reconcile the ledger.

### Local hardening results

The rebuilt image passed four recovery drills and two shared checks.
An absent worker, missing membership lock grant, excess role update
privilege and schema creation access each kept shared readiness at 503.
With the reviewed grants, the worker completed a mock investigation,
the reviewer could read its evidence and one CAD 29 receipt survived
replay. A stopped worker with an aged poll triggered a second alert.
During database loss both readiness and the worker probe returned 503
while liveness stayed at 200. The restored local database passed
readiness but correctly reported `worker_missing`.

The recovery sample counted one lease retry, one approval conflict and
zero ledger inconsistencies. The case including recovery took 40,579.527 ms.
Cold and warm mock turns took 0.011 and 0.045 ms. Each bucket contains one
sample. The final repeat also checked that a worker given the API login
refused to claim the waiting case and recorded no heartbeat. All six
checks passed again with the same counts and a 39,483.729 ms case.
The two mock turns took 0.011 and 0.042 ms. These timings include a
deliberate crash wait and do not measure sustained throughput.

The [checkpoint](implementation-status.md#production-hardening-2026-12-22)
separates the additional browser tests with signed fixtures from these
repeatable container checks.

## Production check on 2026-12-22

**Historical baseline before hardening.** The local simulation passed. Two common deployment
configurations failed before an operator could enter the console. In both
cases `/health/ready` reported 200. Readiness then checked only database
connectivity and the migration head. See the [current checks](#production-hardening-on-2026-12-22).

| Local test | Observation | Required before release |
| --- | --- | --- |
| TLS ends at a proxy that forwards HTTP to the image's default command | Login returned 403 `origin_denied` even with the public Host and forwarded HTTPS scheme. | Specify how the API receives the verified public origin. Test the registered callback through the actual ingress. |
| Non-owner application role with read access but insufficient row lock privileges | The offline configuration check passed. The signed test callback returned 503. Five lock probes returned PostgreSQL `42501`. | Have the database owner verify positive lock tests and negative write tests under the actual runtime roles. |
| API running before the separate worker | A case remained queued while readiness returned 200. Starting the worker produced one pending proposal. | Monitor worker progress and [queue age](#read-the-signals) independently. Prove that a stopped worker triggers an alert. |

### HTTPS and sign-in

The [Docker command](../Dockerfile) sets `--no-proxy-headers`. The
[origin check](../ops_agent/actors.py) requires the exact HTTPS origin
in the registered callback. The original test used a temporary proxy
configuration. The shipped [ingress contract](#configure-one-public-origin)
keeps server-level proxy processing off.
See [FastAPI's proxy guidance](https://fastapi.tiangolo.com/advanced/behind-a-proxy/).

For a local control, two separate Edge contexts used the production UI
over HTTPS. The flow passed both with direct TLS and with a temporary
TLS proxy that preserved Host, replaced the forwarded scheme and was
the only trusted peer on loopback. The proxy run returned two 303
callbacks, two 204 logouts and no HTTP 5xx responses. The desktop analyst
opened a case. A reviewer at 390 px confirmed the target. The receipt
after reload matched the sole CAD 29 refund and the decision audit
matched the reviewer and proposal. Both sessions ended.

The browser used a temporary self-signed certificate accepted in isolated
test contexts. The identity provider was simulated with signed tokens,
PKCE and a cross-site form POST. The tests exercised secure cookies but
did not validate a public certificate chain or a real tenant. These were
one-off local tests, separate from the regular demo and CI commands.

### Database role check

PostgreSQL requires UPDATE privilege on at least one column of a locked
table for [SELECT with a locking clause](https://www.postgresql.org/docs/17/sql-select.html).
Plain reads passed on all five tables below. Each corresponding lock
failed even though the role could also insert and delete login sessions.

| Table | Where a row lock is needed |
| --- | --- |
| `memberships` | [Sign-in](../ops_agent/oidc.py), request authorization and worker revalidation |
| `login_sessions` | [Session validation and logout](../ops_agent/actors.py) |
| `customers` | [Case creation](../ops_agent/investigations.py) and scoped payment checks |
| `invoices`, `payments` | [Evidence refresh](../ops_agent/gateway.py) and [human review](../ops_agent/review.py) |

For a repeat, use an isolated migrated copy with synthetic fixtures. As
the candidate API role, compare a plain SELECT with `FOR SHARE` on each
of the first three tables and `FOR UPDATE` on the last two. Also exercise
logout and worker execution, which take stronger locks on session and
customer rows respectively. Roll back the probe transactions. Test the
actual workflow including the other tables used for run and review writes.

In the positive control, a disposable non-owner role could lock the rows.
Temporary database triggers denied UPDATE statements on all five tables.
The role lacked membership insertion, deletion, truncation and trigger
privileges. This isolated fixture was removed after testing. The new
[service grant procedure](#migrate-and-verify-two-service-accounts) replaces
that temporary setup. Do not grant unrestricted
UPDATE or run the service as the migration owner to make the checks pass.

### Release evidence still needed

Run the [deployment checklist](#before-any-shared-deployment) against
an owner-approved staging release with the actual ingress, identity
provider, database roles and worker. Record the release ID, successful
hosted checks, one synthetic decision and replay, cross-workspace
denials, logout, alert delivery and a separate restore. Define expected
load and recovery targets before measuring them. The local tests used
mock inference and did not measure sustained throughput or assess
deployment-specific dependencies. Keep live inference disabled unless
its use is approved and tested separately.

## Before any shared deployment

- Obtain owner approval for hosting and access. Keep every case synthetic,
  the mock provider selected and hosted calls disabled. Never publish a
  laptop's Ollama endpoint. Never expose local demo personas through a proxy.
- Name service, identity and database owners. Run the API and a continuously
  scheduled worker independently from the same pinned release. Keep the
  worker and database private. Monitor readiness for routing and liveness
  for process restarts.
- Terminate TLS at the controlled ingress. Reject unexpected hosts, strip
  incoming forwarding headers, and trust only the specific ingress addresses
  if enabling proxy support. Verify HTTPS origin and cookie behavior end to end.
- Supply database and identity secrets at runtime from a secret store, rotate
  them, and use separate migration and least-privilege service identities.
  Require shared OIDC settings on both processes. Register the exact HTTPS
  origin plus `/auth/callback`. Verify the real login, membership isolation,
  CSRF, revocation and logout before inviting reviewers.
- Assign one migration owner. Back up before changes, freeze writers when
  necessary, migrate once, check the head, then release API and worker.
  Set retention, encryption and recovery objectives with the database owner.
  Practice restoring to a separate database and reconcile receipts and audit
  records before cutover. Roll back to the previous image only with compatible
  schema. Otherwise restore separately and reconcile writes since the backup.
- Assign alerts for persistent unready responses, rising queue age, expired
  leases, provider timeouts and conflict spikes. Page the database and
  application owners for any ledger mismatch. Confirm notification delivery
  and run a staging recovery exercise before making a readiness claim.
