# Ops Agent

**Four charges. Three invoices. Which payment should a reviewer refund?**

Ops Agent is a full-stack AI agent for investigating duplicate charges. It
inspects payment records and can propose a refund. A human reviewer makes
the decision, and PostgreSQL keeps a single receipt even when two reviewers
approve at the same time.

[Run locally](#operator-console) · [Three-minute demo](docs/demo.md) · [Architecture](#architecture) · [Model results](#live-model-results) · [Tests](#backend-verification)

![Review screen comparing the original CAD 29 capture and proposed refund on the same invoice](docs/images/pending-review.jpg)

*All four payments are CAD 29.00. Only the highlighted pair shares an invoice.
The later capture is pending review. The refund ledger is still empty.*

> **Local simulation.** The demo runs FastAPI, a Python worker and PostgreSQL
> with synthetic payments and a scripted model. No account, GPU or API key
> is required. No money moves. Optional integrations support Ollama and OpenAI.

## Operator console

Use Python 3.13.5, Node.js 22.19.0 with npm, and a local Docker engine
running Linux containers. Start Docker first. From the repository root,
choose your shell. The initial install requires registry access.

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -c .github/backend-constraints.txt -e '.[test]'
.\.venv\Scripts\python.exe -m pip check
npm.cmd --prefix web ci
npm.cmd --prefix web run build
./scripts/dev.ps1 demo
```

<details>
<summary><strong>Linux with Bash</strong> · interactive demo</summary>

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -c .github/backend-constraints.txt -e '.[test]'
python -m pip check
npm --prefix web ci
npm --prefix web run build
python -B -m scripts.demo
```

The interactive demo uses your browser. For the automated suite on Linux,
see the [Chromium and PowerShell requirements](docs/operations.md#linux).
The recorded local verification used Windows with Linux containers.

</details>

Open the URL printed by the launcher, usually [localhost on port 8000](http://127.0.0.1:8000/console/).
The launcher migrates and seeds a fresh database and starts both processes.
**Ctrl+C discards this session.** To repeat, run just the final command
in the same environment. To keep cases, use [persistent development](#persistent-development).

## Simulated refund workflow

| Try this | What to look for |
| --- | --- |
| **Analyst** → Use sample request → Create case → Investigate | The agent lists four captures and proposes the later payment on the repeated invoice. [Inspect the run](docs/images/investigation.jpg). |
| Switch **Demo persona** to **Reviewer** → Review → open the pending item | Compare the two payment IDs, invoice, capture times and prior refunds. Choose **Approve**, then **Confirm approve**. |
| Refresh and open **Proposal history** | Expand the [receipt](docs/images/approved-receipt.jpg). Its ID should match the one shown immediately after approval. |
| Switch back to **Analyst** and investigate the same customer in a new case | The pair already has a refund. The remaining payments belong to separate invoices. Expect **No refund**. |

Follow the [illustrated walkthrough](docs/demo.md) to check the ledger, or
[run the same investigation from PowerShell](docs/investigations.md#try-a-case-on-windows).

## Architecture

```mermaid
flowchart TD
    UI[React + TypeScript] --> API[FastAPI]
    API -->|Queue case work| DB[(PostgreSQL)]
    DB -->|Claim run| W[Python worker]
    W <-->|Model turns| M[Scripted model, Ollama or OpenAI]
    W --> G[Two-tool gateway]
    G --> P[Eligibility policy]
    P -->|Pending proposal| DB
    API -->|Human reviewer| R[Review transaction]
    R -->|Recheck| P
    R -->|Refund, audit, receipt| DB
```

- **What can the agent do?** [The gateway](ops_agent/gateway.py) accepts
  `list_payments` and `propose_refund`. If a model dismisses a clear duplicate,
  the worker requests clarification. Only the review endpoint can approve.
- **What if the worker stops?** [PostgreSQL leases](ops_agent/worker.py)
  let another worker recover committed work. Model calls happen outside
  database transactions.
- **What if the browser loses the response?** [The review service](ops_agent/review.py)
  checks the reviewer, locks the invoice and revalidates the evidence for
  new approvals. A retry with the same request and key recovers the receipt.

[Trace one request through the code](docs/architecture.md) · [Try an approval replay](docs/api.md#simulated-refund-workflow)

## Live model results

The routine tests use fake model replies. A separate
[live benchmark](docs/live-benchmark.md) runs real models through the API,
worker, policy and PostgreSQL on labelled synthetic cases. It exposed a
protocol bug that 309 passing tests had missed.

| 300 messy synthetic accounts neither version was tuned on | Correct | Errors |
| --- | ---: | ---: |
| Before the fix, `gpt-4.1-mini` | 26.3% | 221 |
| After the fix, same model | 92.7% | 22 (**90% fewer**) |
| After the fix, `gpt-6-luna` (new default) | **99.3%** | 2 (**99% fewer**) |

The test also exposed a backend gap. After closing it, the complete system was right
on 300 of 300 new accounts, including one case where the backend caught the
model's mistake. In a separate stress test, a rogue model made 869 improper refund
requests and none got through. 1,000 simultaneous approvals of 100 proposals
produced exactly 100 refunds.

All accounts are synthetic with fully specified rules. The scores do not
predict accuracy on real disputes. See the [limits](docs/live-benchmark.md#what-this-does-not-show)
and the [current project status](docs/implementation-status.md#resume-here).

## Evaluation catalog

**Would you ship the model that passed 15 cases instead of five?**
In this matched Qwen3-4B experiment, the QLoRA adapter missed every
eligible duplicate. It remains disabled for investigations.

| Historical validation | Eligible correct | Negative correct | Overall | Balanced score |
| --- | ---: | ---: | ---: | ---: |
| 4-bit base | 5/5 | 0/15 | 5/20 | 50% |
| Base with QLoRA adapter | 0/5 | 15/15 | 15/20 | 50% |

The balanced score weights each group equally. The backend blocked all
14 ineligible proposal attempts by the base model. Each still counted
as a model failure. Open **Evaluations → Matched validation → 5 regressions**
to [inspect the archived cases](docs/evaluation.md) without running inference.

## Backend verification

The [24 December 2026 local run](docs/implementation-status.md#resume-here)
used disposable databases and mock inference. Run these commands after
the first build. On Windows, `browser` and `demo-check` require Edge.

| PowerShell | Recorded result | What it exercises |
| --- | --- | --- |
| `./scripts/dev.ps1 verify` | 335 tests and six scenarios passed | Migrations, policy, competing approvals and provider contracts |
| `./scripts/dev.ps1 browser` | 26 Playwright checks passed | TypeScript build, sessions, stale evidence, overlapping requests and lost responses |
| `./scripts/dev.ps1 demo-check` | Four checks passed | Separate browser contexts, one receipt after reload, second case and model comparison |
| `./scripts/dev.ps1 recovery` | Four recovery drills and two shared-mode checks passed | Worker crash, replay, outage, restore, service permissions and alerts |

Use the [explicit backend selection](scripts/verify_backend.py) with `PYTEST_ADDOPTS`
unset. The [GitHub Actions workflow](.github/workflows/backend.yml) defines
the hosted checks, which [pass on Linux](https://github.com/Tezfai/ops-agent/actions/workflows/backend.yml)
for `main`. Live OIDC, public ingress and alert delivery still need
verification before a shared release.

## Documentation

| I want to… | Start here |
| --- | --- |
| Present the project or explore the UI | [Guided demo](docs/demo.md) · [Mobile review](docs/images/review-mobile.jpg) |
| Understand the system or build a client | [Architecture](docs/architecture.md) · [HTTP API](docs/api.md) · [Investigation lifecycle](docs/investigations.md#console-api-contract) |
| Understand the ML work | [Live benchmark](docs/live-benchmark.md) · [Evaluation results](docs/evaluation.md) · [Experiment recipes](docs/experiments.md) |
| Configure or operate a service | [Optional integrations](docs/owner-setup.md) · [Verification and recovery](docs/operations.md) |
| Contribute or resume work | [Project rules](AGENTS.md) · [Implementation status](docs/implementation-status.md) · [Build plan](OPS_AGENT_BUILD_GUIDE.md) |

<details>
<summary><strong>Keep a local database or enable optional providers</strong></summary>

## Persistent development

### Local PostgreSQL (recommended, no accounts needed)

Use this path to keep cases between sessions. Select a local Docker
context and leave `DOCKER_HOST`, `OPS_AGENT_PG_ADMIN_PASSWORD` and
`OPS_AGENT_DB_PASSWORD` unset. It uses the named Docker
volume `ops-agent-pgdata` and credentials generated in ignored
`.env.postgres`. It also reads interactive settings from the project
`.env`. For a mock-only session set `$env:MODEL_PROVIDER = 'mock'` and
`$env:ALLOW_HOSTED_CALLS = 'false'` in both PowerShell terminals. If Windows reserves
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
Keep API and worker settings aligned. The temporary `demo` uses mock unless
you [choose a real model](docs/live-benchmark.md#run-it).

- [Owner setup](docs/owner-setup.md) covers optional Ollama, OpenAI, Neon,
  OIDC, CI and diagnostics. Hosted calls require explicit opt-in and may
  incur charges. Never publish local personas or a laptop model endpoint.
- [Investigation guide](docs/investigations.md#provider-calls) explains
  requested versus reported model identity, data sent and failure handling.
- [Experiment reference](docs/experiments.md) preserves separate CLI and
  training procedures. Neither belongs to the local demo.

</details>
