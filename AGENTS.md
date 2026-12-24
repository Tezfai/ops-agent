# Project rules

- This is a simulation. Do not connect refund actions to real payment systems.
- The simulated duplicate refund backend uses FastAPI, PostgreSQL, SQLAlchemy,
  Psycopg 3, and Alembic. The hosted agent is separate from the backend.
- The backend, not an agent or client, owns refund eligibility and approval.
- Apply each approved refund exactly once, including under retries and
  concurrent requests. Enforce this in the database and test it.
- Equal payment amounts on different invoices are not duplicates. Define and
  test duplicate detection using invoice identity and appropriate payment data.
- Keep credentials in the ignored local `.env`, never in source, logs, or
  commits. Do not expose connection URLs or API keys in error messages.
- Add focused tests for behavior and migrations when implementing the backend.
- The agent may inspect payments and create proposals, but never approve or
  execute refunds. Approval requires the separate backend endpoint.
- Send only synthetic demo data to hosted providers. Do not send secrets.
- Benchmark held-out families are for final comparison only; never use them
  for training, prompt tuning, or model selection during development.
- Do not add a UI or fine-tuning until those milestones are requested.

## Verification

- For a repeatable walkthrough, follow docs/demo.md. Build the console and
  run `./scripts/dev.ps1 demo-check` to check both roles, the ledger and
  evaluation regressions on a fresh database. Use `./scripts/dev.ps1 demo`
  for an interactive session. Never reset a saved volume for a rehearsal.
  Keep web/demo-check.mjs bound to its own temporary server. Review any
  captured images for synthetic content before copying them into docs.
  Keep case, proposal and receipt screenshots from the same rehearsal.
- Run `./scripts/dev.ps1 verify` with local Docker for backend CI parity.
  Keep Docker context and database isolation covered by `tests/test_dev.ps1`.
  Verify that inherited database routing cannot redirect the disposable
  gates or demo, including when invoking their Python modules directly.
  Keep the explicit safe test selection in scripts/verify_backend.py.
  Never point it at a shared database or use paid inference in CI.
- Run `./scripts/dev.ps1 recovery` for packaging, operational or recovery
  changes. See docs/operations.md for Linux commands. Keep the drill on
  isolated, temporary containers. Never restore over the demo volume.
  Preserve the shared-mode checks with separate API and worker roles.
  Cover denied writes, successful row locks, stale or missing polls and
  the single receipt after replay. Exclude heartbeat data from restores.
  Keep Uvicorn proxy processing disabled. Only the shared application can
  trust a replaced HTTPS scheme from an explicitly listed socket peer.
- For console changes run `npm.cmd --prefix web ci` on a fresh checkout,
  then `./scripts/dev.ps1 browser` for type checks, build and Playwright.
  Preserve separate analyst and reviewer sessions. Check for one refund
  after reload, overlapping reviewer submissions and a lost response.
  The web build type-checks nullable API assertions in `web/api.ts`.
  Keep the queue default, requested model and last reported model distinct.
  For provider checks use synthetic HTTP fixtures. Cover the hosted budget,
  unconfirmed responses, duplicate JSON fields, unsupported negative
  decisions, multiple candidates and access changes. Keep local and hosted inference
  disabled in routine checks except through in-memory test transports.
  To isolate response timing without Docker or a browser, run
  `npm.cmd --prefix web test -- response-body.spec.js --workers=1`.
- Evaluation checks use the tracked sanitized archive and development
  reports. Keep the API independent of private pilot files and training
  packages. Run `python -B -m scripts.diagnose_qlora` for a read-only audit.
  See docs/evaluation.md before interpreting scores or missing evidence.

## Handoff and local review workflow

- Read [Resume here](docs/implementation-status.md#resume-here) and the plan
  in OPS_AGENT_BUILD_GUIDE.md first. Work on one authorized feature at a time.
  Stop for owner review before starting the next one.
- For model questions, start with the [live benchmark](docs/live-benchmark.md).
  Never run it in CI. Tune on `dev` only, report `final` for frozen code, and
  keep model mistakes visible even when the backend blocks them. Paid runs
  need the owner's approval and `--allow-billable`. After changing the gateway,
  policy or approvals, also run the free `python -B -m scripts.safety_stress`.
- For earlier local AI results, consult the [Ollama measurements](docs/owner-setup.md#local-inference-results).
  Distinguish the scripted demo, opt-in live tests and archived QLoRA
  validation. Keep overlapping cases and unsuccessful configurations visible.
- End every completed task with a copy-ready Copilot review prompt tailored
  to the changes, checks and remaining risks. Request a read-only review
  with file and line references, a verdict and no Git writes.
- Keep the guide, README, status and local journal consistent with changes.
  Record verification, open risks and the next safe action in the checkpoint.
  The tracked docs must suffice for a handoff without the private journal.
  Update the linked architecture, demo, owner setup, operations, API,
  investigation, evaluation and experiment references when their behavior
  changes. Keep historical results separate from new measurements.

- For each batch of Codex edits, append a dated entry to the local
  `CODEX-JOURNAL.md` at the repository root. Create it if missing. List
  changed files, what changed and why, checks and results, and anything
  left to review. Keep secrets and connection details out of the journal.
- Leave staging, commits, and pushes to the owner.
- Keep `.gitignore` current as new tooling is added. Ignore secrets, local
  environments, editor state, logs, temporary output, caches, coverage and
  browser artifacts; never hide required source, tests, lockfiles, migrations,
  shareable workspace configuration or `.env.example`.
