# Ops Agent

Ops Agent investigates suspected duplicate charges. An analyst opens a case,
a worker checks synthetic payment evidence, and a human reviewer decides
whether to approve a simulated refund. PostgreSQL prevents a second refund
for the same payment, even if two reviewers race or a response goes missing.

**Local demo verified on Windows.** No new keys, cloud account, GPU or real
payment processor are needed. Shared staging and production remain unverified.
The [shared-mode checks](docs/operations.md#production-hardening-on-2026-12-22)
now exercise trusted HTTPS forwarding, separate database roles and worker
alerts in isolated containers. Real sign-in and alert delivery still need
an owner-approved staging test.

[Three-minute tour](docs/demo.md) · [Architecture](docs/architecture.md) · [Owner setup](docs/owner-setup.md) · [Current checkpoint](docs/implementation-status.md)

![Reviewer comparing two CAD 29 captures on the same invoice with two unrelated charges](docs/images/pending-review.jpg)

## Operator console

Run from the project root with Python 3.13.5, Node 22.19.0, npm and
Docker Desktop running Linux containers. Use a local Docker context.
The first install needs registry access. On a fresh Windows checkout,
run each command in PowerShell and stop if it fails.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c .github/backend-constraints.txt -e '.[test]'
.\.venv\Scripts\python.exe -m pip check
npm.cmd --prefix web ci
npm.cmd --prefix web run build
./scripts/dev.ps1 demo
```

On an initialized checkout just run **`./scripts/dev.ps1 demo`**.
Open [the console](http://127.0.0.1:8000/console/) in a fresh tab once the
terminal prints the URL. Use `-ApiPort 8001` if 8000 is busy. The command
starts the API, mock worker and an empty temporary database, applies
migrations and seeds four synthetic captures. Ctrl+C discards this session.
It ignores the project `.env` and leaves saved demo data alone.

For Linux see [the equivalent commands](docs/operations.md#linux).
To rehearse automatically on Windows with Edge installed, run
`./scripts/dev.ps1 demo-check`. It starts its own server, uses distinct
browser contexts and checks the receipt against the refund ledger.

## Simulated refund workflow

1. As **Analyst**, select **Use sample request** in the empty queue, then
   **Create case** and **Investigate**. Compare the two matching captures
   on one invoice against the two unrelated payments. A pending proposal
   has no refund yet.
2. As **Reviewer**, open **Review**, inspect the proposed payment and
   choose **Approve** followed by **Confirm approve**. Refresh and check
   the same receipt in **Proposal history**.
3. As **Analyst**, investigate the two separate invoices in a new case.
   The original duplicate is already refunded. The remaining equal amounts
   belong to different invoices and produce no new proposal.

The [walkthrough with screenshots](docs/demo.md) shows the exact evidence,
the reviewer decision and a comparison of archived model outcomes. Direct
clients can use the [API and replay example](docs/api.md#simulated-refund-workflow).

## Architecture

~~~mermaid
flowchart LR
    Analyst -->|Open case| UI[React console]
    Reviewer -->|Confirm decision| UI
    UI --> API[FastAPI]
    API -->|Queue run| DB[(PostgreSQL)]
    Worker[Python worker] <-->|Claim and persist steps| DB
    Worker --> Model[Scripted model by default]
    Worker --> Gateway[Evidence and proposal tools]
    Gateway --> Policy[Backend eligibility]
    API -->|Reviewer only| Review[Review transaction]
    Review --> Policy
    Policy --> DB
    Review -->|Refund, audit and replay receipt| DB
    API -->|Read only| Reports[Verified synthetic reports]
~~~

The model has no approval tool. The worker asks for clarification if a
model dismisses a possible duplicate or picks between two plausible
pairs. A proposal that fails the refund policy on unchanged evidence
fails the investigation. Changed evidence triggers a fresh review.
The review endpoint checks identity, proposal version and **both**
payments under lock. Correcting their order after a refund cannot make
the other capture refundable. See [how the worker checks a decision](docs/architecture.md#evidence-and-run-outcomes)
and the [case, run and activity API](docs/investigations.md).

## Evaluation catalog

Open **Evaluations → Matched validation** to compare 20 historical cases.
The QLoRA adapter passed 15/20 versus the base model's 5/20. It missed
**all five eligible duplicates**. Both scored 50% with the eligible and
negative groups weighted equally. The adapter remains experimental and
is unavailable for investigations. The [evaluation report](docs/evaluation.md)
separates those results from development runs and documents missing evidence.

## Backend verification

With the dependencies above installed, use the same gates as
[GitHub Actions](.github/workflows/backend.yml). All use disposable local data.

| PowerShell command | What it checks |
| --- | --- |
| `./scripts/dev.ps1 verify` | Local Docker checks, Ruff, [nine explicitly selected modules](scripts/verify_backend.py), migrations, concurrency, plain and mock scenarios |
| `./scripts/dev.ps1 browser` | TypeScript, Vite, Edge, overlapping reviews, lost responses, access changes and evaluation views |
| `./scripts/dev.ps1 demo-check` | Fresh four-capture walkthrough with the built UI and an independent worker |
| `./scripts/dev.ps1 recovery` | Non-root image, worker crash, receipt replay, outage, fresh restore, shared roles and worker alerts |

Unset `PYTEST_ADDOPTS` before verification. The backend gate rejects
skips and partial selection. Training utilities are a separate manual
workflow option. Keep reserved benchmarks out of routine development.
See [operations and measured outcomes](docs/operations.md).

## Persistent development

### Local PostgreSQL (recommended, no accounts needed)

Use this path to keep cases between sessions. Select a local Docker
context and leave `DOCKER_HOST`, `OPS_AGENT_PG_ADMIN_PASSWORD` and
`OPS_AGENT_DB_PASSWORD` unset. It uses the named Docker
volume `ops-agent-pgdata` and credentials generated in ignored
`.env.postgres`. It also reads interactive settings from the project
`.env`. For a mock-only session set `MODEL_PROVIDER=mock` and
`ALLOW_HOSTED_CALLS=false` in both terminals. If Windows reserves
55432, set `$env:OPS_AGENT_PG_PORT = '15432'` in **each** terminal
before setup and startup, using an available port.

```powershell
./scripts/dev.ps1 setup
./scripts/dev.ps1 doctor
./scripts/dev.ps1 start
```

Run `./scripts/dev.ps1 worker` in a second terminal. Build the console
before starting the API. The setup seeds missing data and preserves prior
decisions. For later starts use just `start` and `worker`. Stop both with
Ctrl+C, then run `./scripts/dev.ps1 stop` to preserve the volume.
Use `./scripts/dev.ps1 metrics` while the database is running.
For UI development, `npm.cmd --prefix web run dev` proxies API and login
requests to the loopback server. Use the built same-origin UI for shared mode.

## Investigation providers

Before upgrading an existing persistent installation, stop the API and
worker, back up the demo database and run `./scripts/dev.ps1 migrate` for
head `0008_runtime_health`. Rebuild with `npm.cmd --prefix web run build`.
Keep API and worker settings aligned. The temporary `demo` always uses mock.

- [Owner setup](docs/owner-setup.md) covers optional Ollama, OpenAI, Neon,
  OIDC, CI and diagnostics. Hosted calls require explicit opt-in and may
  incur charges. Never publish local personas or a laptop model endpoint.
- [Investigation guide](docs/investigations.md#provider-calls) explains
  requested versus reported model identity, data sent and failure handling.
- [Experiment reference](docs/experiments.md) preserves separate CLI and
  training procedures. Neither belongs to the local demo.

For maintainers, read the [working agreement](AGENTS.md),
[checkpoint](docs/implementation-status.md) and [build guide](OPS_AGENT_BUILD_GUIDE.md)
before making changes. The owner handles staging, commits and publication.
