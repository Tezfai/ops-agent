# Implementation status

## Resume here

**24 December 2026 · Live benchmark, provider protocol fix and new hosted default**

The ten planned features and local hardening are complete. The latest task
measured the real agent, found a protocol bug and fixed it. No new feature is in
progress. Older checkpoints describe what was known on their dates.

| Question | Current answer |
| --- | --- |
| What was wrong? | With `gpt-4.1-mini`, protocol v2 got 57 of 160 unseen cases right. 58 runs failed as `malformed_response` because one request allowed both a tool call and a final answer. Fixtures never produced that reply. |
| What changed? | Protocol `investigation-v3` in `providers.py` allows one kind of answer per turn, groups evidence by invoice and keeps database IDs on the server. The gateway also stops a proposal when another invoice in the account needs a person. Policy, review and schema are unchanged. |
| What is the result? | On 300 messy accounts written after v3 was frozen, errors fell from 221 to 22 with the same model and to 2 with `gpt-6-luna`. After the gateway fix the system got 300/300 on new accounts. On single situations the same model scored 160/160 on the same cases. `gpt-6-luna` also scored 160/160. Local Qwen3 4B scored 29/32. See the [live benchmark](live-benchmark.md) for limits. |
| What runs by default? | `demo` and `demo-check` still use the scripted model. `scripts.demo --provider openai --allow-billable` opts in to a real one. |
| Which defaults changed? | `OPENAI_MODEL=gpt-6-luna`, because `gpt-4.1-mini` shuts down on 14 January 2027. `SMALL_MODEL_MAX_TOKENS=3072`. Local calls may take 75 seconds. |
| Does hosted CI work? | Yes. GitHub Actions passed all backend, browser, demo and recovery steps on Linux for [`05a89c9`](https://github.com/Tezfai/ops-agent/actions/runs/51672264295), which has protocol v3. Older notes that call it unverified are historical. |

**Verification on this change**

Run on Windows with local Docker after the gateway change. The live launcher row predates it.

| Gate | Result |
| --- | --- |
| `verify` | 335 backend tests passed, plus lint and the plain and mock scenarios |
| `browser` | 26 Playwright checks passed. |
| `demo-check` | Passed on a fresh database |
| `recovery` | Four drills and the shared-mode checks passed in containers |
| `safety_stress` | 869 improper refund requests and 35 false dismissals, none accepted. 1,000 simultaneous approvals gave 100 refunds for 100 proposals. |
| Live launcher | One OpenAI case was proposed, approved twice with the same key and left one refund. A second investigation proposed nothing. |

**Upgrade note.** Stop the API and worker together. A queued external run pinned
to v2 stops with `provider_config_changed` and can be investigated again.

**Open items**

- Qwen3 4B still misses some cases. A stronger local model needs an
  owner-approved download.
- The rules are fully specified and the model never sees the customer's message,
  so fixed code could solve these cases. Letting the model read that message
  changes what data leaves the server and needs an owner decision.
- Live OIDC, a public certificate, alert delivery, load and a staging restore are
  still unverified. This is not production ready.

**Next safe action.** Review this change, then decide on the open items.

Persistent progress record for `OPS_AGENT_BUILD_GUIDE.md` (version 1,
13 December 2026). Update after every feature. If work is interrupted, recheck
`git status` and follow the resume checkpoint within the current authorization.

Status labels: **verified** (tested in this checkout), **partial**, **missing**,
**blocked**. README claims are not treated as verification.

## Working agreement

- The original clean audit was on `main` at `2a29f81`. Use the latest
  checkpoint and local Git status for the current review base.
- The owner stages, commits and pushes. No Git writes by the agent.
- One feature at a time; stop after each feature for an explicit "continue".
- `.env` is never read, printed or edited by the agent.

## Live local inference check (2026-12-24)

Historical. Protocol v3 in [Resume here](#resume-here) replaced this setup.

At `99a0de3` the [Ollama walkthrough](owner-setup.md#local-inference-results)
passed both browser cases with the installed Qwen3 4B model on the RTX 3070
at 2,048 tokens. The standard demo still uses mock inference. The stock
1,024-token local setting was unreliable. No defaults, provider code,
stored demo data or credentials changed. Review the additional cases and
failure modes before recommending local inference beyond this demo.
The separate API pass matched five of five synthetic outcomes with a
38.201 s median. Same-key replay matched the sole refund. The two browser
cases overlap with those scenarios. No hosted calls, training or held-out
benchmarks were run. Next step is owner review before any runtime changes.

## Resume checkpoint (2026-12-22, post-handoff review)

Historical checkpoint. See [Resume here](#resume-here) for the latest handoff.

**Local hardening verified on Windows.** Feature 10 (guide M9) is the
last planned feature. At the start of the public documentation review,
`main` and the local `origin/main` reference both pointed to `0c5c7e5`.
That commit includes Features 9 and 10 and production hardening. The
earlier inventory and suggested commit boundaries below are historical.

**Public documentation review, 22 December 2026.** Start with the
[README](../README.md) and [tour](demo.md). The console build and
`demo-check` passed locally. The [case example](investigations.md#try-a-case-on-windows)
and [approval replay](api.md#simulated-refund-workflow) passed against
separate temporary demos. The first reached a proposed result. The
second returned the same receipt twice and one CAD 29 ledger entry.
The documentation review checked 330 local links and syntax for 17
PowerShell and eight Bash examples. Native Linux execution remains open.
Only documentation changed. The broader test counts below are from the
earlier hardening run. Next step is owner review of the public guides.

**Hold shared release.** The [hardening pass](#production-hardening-2026-12-22)
addresses the three local findings from the [baseline](#production-readiness-review-2026-12-22).
Review the [ingress, grants and monitor](operations.md#production-hardening-on-2026-12-22)
before any staging authorization. No shared service or saved database changed.

### First action

From the initialized project root with Docker Desktop running, run
`./scripts/dev.ps1 demo`. Wait for the printed URL, open
[the console](http://127.0.0.1:8000/console/) in a fresh tab and follow
the [three-minute tour](demo.md). Choose **Use sample request** to open
an editable draft. Ctrl+C discards only that session.
The [fresh install](../README.md#operator-console) needs no new keys.
`./scripts/dev.ps1 demo-check` rehearses the tour on a separate empty
database in Edge. Use the [persistent setup](../README.md#local-postgresql-recommended-no-accounts-needed)
only when you need to keep data.

### What to review

- **Investigation and approval.** The [architecture](architecture.md)
  maps the two tools, role separation, locks, evidence and receipt.
  The real API and worker use PostgreSQL at `0008_runtime_health`. The
  [browser rehearsal](../web/demo-check.mjs) uses the four-payment seed.
  Two contexts represent the analyst and reviewer. Confirming the later
  capture produces the sole simulated refund. The second case lists the
  prior refund and unrelated invoices and creates no new proposal.
- **December 22 review.** Check the [paired comparison](images/pending-review.jpg)
  and [original receipt](images/approved-receipt.jpg). Eligibility checks
  refunds on both captures. A model can no longer silently dismiss a
  clear duplicate. The [review log](#post-handoff-review-2026-12-22)
  records the new regression tests and local connection safeguards.
- **Operational evidence.** The [runbook](operations.md) covers temporary
  databases, structured logs, latency, packaging, recovery and deployment
  conditions. The [operator guide](investigations.md) and [API reference](api.md)
  distinguish case-linked reviews from direct proposals.
- **Model evidence.** The [evaluation report](evaluation.md) explains
  why the adapter remains experimental. The [experiment reference](experiments.md)
  keeps historical CLI and training procedures outside the demo. No saved
  reports, data exports or model weights were changed.
- **Owner decisions.** No additional integration is required. Review
  [costs, opt-ins and disable steps](owner-setup.md) before considering any
  external service. First review the fresh demo and working-tree changes.
  If published later, check the hosted workflow before reporting CI success.

### Verification and limits

The [December 22 verification log](#production-hardening-2026-12-22) records
309 backend tests with zero skips, six scenarios, 26 Playwright checks,
four rehearsal checks, four recovery drills and two shared-mode checks.
Local Docker, PostgreSQL, FastAPI, the worker,
TypeScript, Vite and Edge were exercised. Identity-provider and inference
contracts used fixtures. That run did not log in to an identity
provider, request inference, train, evaluate reserved families or provision
a service. No real payment integration exists.

**Still unverified** are hosted Actions, native Linux host setup, live
OIDC and hosted model compatibility, and staging deployment and recovery. This
checkout has no staging or production readiness claim. The earlier
Windows port restriction for the saved demo remains a separate issue.
Temporary runs use dynamic database ports. Persistent startup on the
alternate port was not retested. Remaining historical API and test
matrix gaps are marked in the [capability map](#2-capability-map-against-the-guide).
Before any [shared trial](owner-setup.md), review the ingress trust
boundary, both [service accounts](operations.md#migrate-and-verify-two-service-accounts)
and [worker alert delivery](operations.md#monitor-the-worker-separately).

### Suggested owner commit boundaries

Historical grouping before `0c5c7e5`. These changes are now in that commit.

1. Feature 9 operational events, SQL and event summaries, settings
   isolation, Ruff, tests and disposable database runner.
2. Feature 9 Docker package, recovery, workflow and runbook. Keep
   verification commands with the files they invoke.
3. Feature 10 launcher, browser rehearsal, workflow step, documentation
   and screenshots.
4. Final scan corrections, context guard and fixture, type checks and
   final checkpoint. Keep the metrics regression with its query change.
   Review overlapping hunks in
   `scripts/dev.ps1`, `.github/workflows/backend.yml` and the Markdown
   files. Keep the ignored journal out of Git.
5. December 22 policy, provider and environment safeguards with their
   tests. Keep the console extraction, Docker file allowlist, Playwright
   coverage and updated images together. See the [review log](#post-handoff-review-2026-12-22).
6. Production hardening with migration 0008, the grant generator, proxy
   configuration, health queries, monitor, recovery and shared probes,
   regression tests and runbook. Do not omit the new untracked files.

These are suggestions for the owner. The following checkpoints and
feature log are historical. Their old next steps do not authorize work.

### Historical Feature 9 checkpoint (2026-12-21, operations and recovery)

**Stop for owner review before Feature 10.** Local base `6992ca4` on
`main` contains Feature 8. Include new files when reviewing this unstaged
batch, particularly the Dockerfile, build allowlist, operations module,
temporary database runner, drill and probe, tests and
[operations runbook](operations.md). The owner controls all Git writes.

- The image includes the console and three portable reports. Default
  startup requires shared identity configuration. Only the isolated
  drill overrides the image to use synthetic local personas and mock
  inference. Schema head remains `0007_run_providers`.
- From the project root with local Docker and the test dependencies,
  run `./scripts/dev.ps1 verify`, `./scripts/dev.ps1 browser` and
  `./scripts/dev.ps1 recovery`. Refresh the test extras for Ruff and run
  `npm.cmd --prefix web ci` on a fresh checkout. See
  [prerequisites and Linux commands](operations.md#run-the-gates).
- Verified locally with 261 backend tests, six scenarios, 26 Edge checks,
  three optional utility tests, and all four recovery drills. A lost
  response and a fresh restore both preserved the sole simulated refund.
  See the [measurements](operations.md#local-results-on-2026-12-21).
- Windows denied the persistent demo port 55432. Verification now uses
  disposable containers and dynamic ports. For the separate demo, set
  `$env:OPS_AGENT_PG_PORT = '15432'` in each terminal if free. The port
  accepted a loopback bind. The existing demo was left stopped and its
  startup with this override was not exercised.
- Hosted Actions, native Linux host setup, live OIDC, live providers and
  shared recovery remain unverified. No deployment, training, paid
  inference, holdout access or schema changes. Review this batch, then
  await explicit authorization for Feature 10 (M9, final handoff).

### Historical Feature 8 checkpoint (2026-12-20, evaluations and glass console)

**Stop for owner review before Feature 9.** Base `10826af` on main
includes Feature 7. The owner controls all Git writes. Review new files
alongside the tracked diff, especially the portable archive, its loader,
the offline diagnostic, tests, React view, CSS and WebP assets.

- The [operator console](../README.md#operator-console) now includes
  [Evaluations](http://127.0.0.1:8000/console/#evaluations) and a dark,
  responsive glass design. The [API map](investigations.md) and
  [diagnostic report](evaluation.md) document the data and limitations.
- Backend checks passed 252/252 and both three-case scenario suites.
  TypeScript, Vite and 26 Playwright checks passed. The separate offline
  tokenizer check covered all 45 assistant turns. See the last log entry.
- No new credentials, dependency or migration. On an initialized 0007
  checkout run `npm.cmd --prefix web run build`, then `./scripts/dev.ps1 start`
  and `./scripts/dev.ps1 worker` in separate terminals. Use
  [the upgrade steps](../README.md#investigation-providers) first if the
  existing database predates 0007. The persistent demo was not changed.
- The original hosted report is absent. The matched run lacks returned
  payment data and exact outputs. No causal diagnosis or new model result
  is claimed. Keep the adapter experimental and the holdout sealed.
  Live OIDC, live providers and hosted CI remain unverified.
- Next, review the changes together. If authorized afterward, Feature 9
  should include the three catalog files and console assets in packaging
  and check recovery with an isolated database.

### Historical Feature 7 checkpoint (2026-12-19)

**Stop for owner review before Feature 8.** Base `77d0234` on main includes
6b. This working tree also contains the earlier ignore and L2 changes.
Include new files `ops_agent/providers.py` and
`alembic/versions/0007_run_providers.py` in review. The owner stages,
commits and pushes.

The default is `mock`. The optional server-selected provider is local
Chat Completions or OpenAI Responses. The latter requires explicit
authorization, a key and the seeded synthetic account. A worker reserves
each external turn before dispatch, persists bounded metadata and never
replays an unconfirmed request. Approval remains a separate human action.
See [provider setup](../README.md#investigation-providers) and
[API, budgets and recovery](investigations.md#provider-calls).

Local verification passed 232 backend tests, both three-scenario suites,
the TypeScript and Vite build, ten browser tests and 15 response timing
tests. Both external providers used in-memory HTTP fakes. See the latest
log entry for the verification boundary. Migration head `0007_run_providers`
was exercised in disposable schemas. The persistent demo was not migrated.
Stop old API and worker processes before upgrading an existing demo. Back up
first, run `./scripts/dev.ps1 migrate` and rebuild the web bundle.

Live provider behavior and model identity, hosted Linux Actions and live
OIDC remain unverified. L3 performance changes still require measurements.
Feature 8 covers the read-only evaluation catalog and QLoRA diagnostics.
Keep reserved families and training work out of routine verification.

### Historical backend CI checkpoint

Owner requested backend GitHub Actions first and Playwright planning only.
Starting checkout was clean on main at 7d5d57c. The workflow and supporting
changes are local and unstaged. See the latest verification entry below.
After owner publication, confirm the first Linux Actions run. Stop for
review before starting Feature 6. Playwright is planned in guide section 9.
No browser dependencies installed or UI changes made.

### Feature 5 baseline (2026-12-17)

**Stop for owner review.** Features 0 through 5 are locally verified within
their recorded limits. Feature 6 (operator UI, guide M5) is not authorized.
Feature 5 work originally began at 42e7779 and is included in 7d5d57c.

- [Full plan](../OPS_AGENT_BUILD_GUIDE.md) and [current API contract](investigations.md).
  Use section 7 below for feature numbering and section 8 for evidence.
- Local demo is at 0006 with four synthetic payments, zero proposals and
  zero refunds at migration verification. No external services are needed.
- VS Code Copilot follow-up: **176 passed, 0 failed, 0 skipped**, including
  97 PostgreSQL integration tests. Plain and mock scenarios passed 3/3 each.
  See the final Feature 5 entry for verification, limits and repro commands.
- Next: owner review of the Feature 5 corrections. No new migration after
  0006. Do not resume old activity cursors. After explicit authorization
  for Feature 6, recheck Docker, run the local integration
  suite, start the API and worker separately, then follow guide section 9.
  Read the Feature 5 follow-up below, including snapshot checks, stale
  blockers, review pagination, activity_changed and the restricted auditor feed.
  Resume via latest_run_id and status_url. Keep review separate.
  No new providers, training, deployment or held-out evaluation.

<details>
<summary>Superseded handoff after Feature 4</summary>


**Stop here.** Features 0-4 are verified locally. Feature 5 is not started
or authorized. After explicit owner approval only: recheck Git and Docker,
run `.\scripts\dev.ps1 test -PytestArgs tests\test_integration.py` (54 tests
at this checkpoint), then plan the scoped case/run migration against guide
§§6-8 and §14 M4. Do not use a remote database. See §7 and the Feature 4
log at the end for verification and remaining limits.

- Started from `main` at `503af17` with this document already modified,
  nothing staged. Owner handles all Git writes.
- `ops-agent-postgres` on `127.0.0.1:55432`: demo `ops_agent` upgraded to
  `0004_workspace_identity`, one `local-demo` customer, 4 payments, zero
  proposals/refunds/audit events/keys/memberships/login sessions. Tests use
  `ops_agent_test` and disposable schemas. No Neon connection.
- Feature 4 is the FastAPI identity layer in front of every business route.
  `ops_agent/actors.py` resolves capabilities; `ops_agent/oidc.py` handles
  optional shared login. Legacy and v1 routes share handlers. See README
  for the route matrix, loopback demo and owner setup.
- **Future invariant:** retain the initiating human ID and workspace when
  delegating to a worker; a worker ID must not replace the operator for
  reviewer separation. Current local CLI is a two-tool worker, not a
  shared worker account. A future console should use `/api/v1/me` and
  handle 401/403 even on retries; never infer authority from a cached role.
- 132 passed, 0 skipped in the seven safe files. Real PostgreSQL, fake
  provider HTTP with real signature checks. Live OIDC/TLS, browser sign-in,
  deployment roles and shared staging are **not verified**.

<details>
<summary>Historical pre-Feature 4 checkpoint (12:17, superseded; do not resume here)</summary>

Read this section first after a conversation compaction.

### State at checkpoint

- Branch `main`, HEAD `503af17` ("added DBAPIError import ..."), preceded by
  `3bccbb9` ("implementation of ops agent features and initial setup"). The
  owner committed all Feature 1-3b work; **working tree clean, nothing staged**.
- Docker daemon was **not running** at checkpoint time. Start Docker Desktop,
  then `.\scripts\dev.ps1 status` / `.\scripts\dev.ps1 test`. Volume
  `ops-agent-pgdata` and the ignored `.env.postgres` persist across restarts.
- Local DBs (container `ops-agent-postgres`, `127.0.0.1:55432`): `ops_agent`
  demo at `0003_review_decisions` (4 payments, 0 proposals, 0 refunds, 0 audit
  rows at last check); `ops_agent_test` for tests. Neon is untouched and was
  never migrated past whatever it had before this work.

### Complete (verified)

Features 0, 1, 2, 3 and 3b (see §7 and §8). Last full run, 2026-12-16 on local
PostgreSQL: `.\scripts\dev.ps1 test -PytestArgs tests\test_health.py,tests\test_settings.py,tests\test_agent.py,tests\test_local_model.py,tests\test_integration.py,tests\test_sft_dataset.py,tests\test_sft_v11.py`
→ **121 passed, 0 skipped**; `scripts\run_scenarios.py` plain and
`--agent mock` → 3/3 each. Not re-run since the owner's commits (code
unchanged since that run, per clean tree; Docker is down).

Never run in this project (untested): `tests/test_training_pilot.py` (needs the
training venv), `tests/test_benchmark.py` (reserved, never collected),
`dev.ps1 reset-demo` (destructive), any benchmark split, any live model call.

### In progress

Nothing. **Feature 4 has not been started**: no Feature 4 code, migration or
test exists. Only the plan below.

### Feature 4 goal (guide §10, §14 milestone 3)

Identity and authorization. In the architecture (guide §4) this is the
"FastAPI: identity and request checks" layer in front of every service: the
server resolves who the actor is, which workspace they belong to and what they
may do, before any case, proposal or review service runs. Exit evidence (§14):
local personas work; shared mode fails closed; unauthorized legacy routes are
tested.

What exists now that Feature 4 builds on:
- `ops_agent/actors.py`: `Actor(actor_type, actor_id, workspace,
  capabilities)` and `resolve_reviewer()`. Only review routes (approve, reject,
  invalidate) use it. Local demo returns `local-demo:reviewer` from loopback
  only; any other `AUTH_MODE` → 401 `authentication_required`.
- `ops_agent/settings.py`: shared mode already refuses to start without
  `AUTH_MODE=oidc`, OIDC settings, https URLs and a strong `SESSION_SECRET`
  (`runtime_problems()`), but nothing calls `require_runtime_ready()` at API
  startup yet.
- Scope is still a hardcoded customer (`ops_agent/demo.py`
  `DEMO_CUSTOMER_ID`); there is no workspace table.
- Legacy routes `GET /payments`, `GET /refund-proposals`,
  `GET /refund-proposals/{id}`, `GET /refunds`, `POST /refund-proposals` have
  **no actor check** (they are scoped only by the hardcoded customer).
- Idempotency receipts are keyed by (workspace, actor_id, operation, key) and
  replayed only after the proposal is locked and scope-checked
  (`ops_agent/review.py` `approve()`).

### Planned Feature 4 design (not implemented; decisions to confirm while building)

1. **Roles → capabilities** (guide §10 table): analyst = read scoped evidence,
   create proposals/investigations; reviewer = read + approve/reject/
   invalidate; auditor = read history only; worker/model = only the two agent
   tools through the gateway. Capabilities are resolved server-side from
   trusted membership data, never from headers or bodies.
2. **Workspaces**: additive migration `0004` adding `workspaces`, nullable
   `customers.workspace_id` → backfill the demo customer into `local-demo` →
   validate → `NOT NULL` (guide §6 staged constraints). Memberships table
   (issuer + subject → workspace, role) for shared mode; local demo uses seeded
   personas. All queries filter by the actor's workspace before pagination;
   out-of-scope IDs → 404 (no existence leak).
3. **Local demo personas**: `local-demo:analyst` and `local-demo:reviewer`
   (plus `local-demo:auditor`), selectable only in `AUTH_MODE=local_demo` from
   loopback. Selection mechanism to decide during implementation (e.g. a
   loopback-only persona header accepted solely in local demo). Not a shipped
   role switcher; refused in shared mode.
4. **Reviewer separation**: record `created_by` on proposals; in shared mode a
   reviewer cannot approve a proposal they initiated (guide §6 step 1). Local
   demo allows it with distinct personas.
5. **Legacy routes**: keep paths as compatibility aliases but require a
   resolved actor and capability on every one (guide §7 "Secure legacy paths
   too"). This changes behavior for the CLI agent, scenario runner and SFT
   generators, which call these routes without identity; they will need a
   worker/analyst actor in local demo. Reserved benchmark code is not inspected
   and may break; record it, do not open it.
6. **Approval receipt replays**: a replay must re-authorize the current actor
   before returning the stored receipt (guide §6 step 2: "returns the persisted
   result after authorization"). Keys stay scoped to (workspace, actor,
   operation); a different actor reusing a key gets their own scope, never
   another actor's receipt. Revoked reviewers get 403, not the receipt.
7. **Shared mode / OIDC**: call `require_runtime_ready()` at API startup.
   Prepare an authorization-code + PKCE integration with a maintained library
   (validate issuer, audience, signature, expiry; bind issuer+subject; secure
   HTTP-only cookies; CSRF on mutations). No external account is needed to
   test fail-closed behavior; a real IdP login is **owner setup** and stays
   unverified until configured.
8. **Log redaction tests** with fake canary values for auth headers/cookies
   (guide §10).

### Blockers and deferred work

- Blocker for running tests: Docker Desktop must be running.
- Possible owner decision during Feature 4: which OIDC library to add (new
  dependency) and whether `GET` legacy routes may stay readable by any
  workspace member or need a specific capability. Default if unanswered:
  every route requires a resolved actor; reads need `read`, writes need the
  specific capability; fail closed.
- Deferred to later features: cases/runs/tool events and audit of proposal
  creation (Feature 5); UI (6); provider hardening and the `settings.py`
  wording noted in Feature 1 (7); evaluation catalog and QLoRA diagnostic (8);
  CI/container/recovery drills (9); handoff docs (10). Training-data hash
  mismatch from CRLF (`*.jsonl`, §4) is still unfixed; candidate fix is a
  `.gitattributes` rule, to be done with Feature 8.
- `.gitignore`: add `node_modules/` when `web/` is created (Feature 6).

### Historical next step from the early audit

1. Start Docker Desktop; run `.\scripts\dev.ps1 test -PytestArgs tests\test_integration.py`
   and confirm 43 passed (baseline after the owner's commits).
2. Begin Feature 4 with step 1-2 of the plan: write the role/capability map in
   `ops_agent/actors.py`, then migration `0004` (workspaces, staged
   `customers.workspace_id`), with tests for guessed/mismatched IDs.
3. Stop after Feature 4 and report. **Do not start Feature 5** without the
   owner's explicit approval.

Owner instruction 2026-12-17 12:17: after compaction, read this file and the
relevant guide sections, check the working tree and resume from this next
step; if Feature 4 is complete, report and wait.

</details>

</details>

## 1. Current flow (as implemented)

The [durable API and worker](investigations.md) use cases, run attempts,
a two-tool gateway and human review. See the [architecture diagram](../README.md#architecture)
and [implemented boundaries](architecture.md).
The separate CLI compatibility flow remains available below.

```text
operator CLI (scripts/agent_demo.py)
  -> run_agent() bounded loop            ops_agent/agent.py:189
     -> model.next_turn()                OpenAIModel (agent.py:78) or LocalChatModel (local_model.py:17)
     -> execute_tool() two tools only    ops_agent/agent.py:164
        list_payments  -> HTTP GET  /payments            local worker, scoped evidence
        propose_refund -> HTTP POST /refund-proposals    new or reused pending proposal
  <- AgentResult (only backend-confirmed proposals are reported)
human reviewer (separate authorized request with version and Idempotency-Key)
  -> POST /refund-proposals/{id}/approve                 ops_agent/review.py -> one simulated refund
```

The CLI above uses HTTP and has no durable run of its own. Durable case
investigations use the separate PostgreSQL worker and the same proposal
service as the HTTP routes. Human approval, audit and receipt commit
together. Neither agent has an approval tool (`agent.py` TOOLS;
`tests/test_agent.py::test_yes_cannot_invoke_approval_tool`).

### Where the backend enforces eligibility

- `evaluate()` in `ops_agent/policy.py`. A payment is eligible only if it is
  `captured`, its amount and currency equal its invoice's, and another
  `captured` payment exists on the **same invoice** with the same amount,
  currency and `payment_method` and a strictly earlier `captured_at`.
  Equal amounts on different invoices are never duplicates.
- `create_proposal()` in `ops_agent/main.py`: workspace-scoped (also limited to
  the seeded customer for local personas); locks invoice then payment; checks
  eligibility before creation or reuse. Three or more captures require manual review.
- `approve()` in `ops_agent/review.py`: checks scoped access, locks invoice,
  payment and proposal, enforces separation, then handles authorized key
  replay or validates version and evidence before committing a new decision.
- Database: `uq_refunds_payment` and `uq_refunds_proposal`
  (`alembic/versions/0001_simulated_refunds.py:64-65`) make a second refund for
  the same payment impossible; composite FK `fk_refund_proposal_payment` ties a
  refund to its proposal's payment.

### Original audit policy table (historical, before Feature 3)

| Evidence | Current behavior | Source |
|---|---|---|
| Later capture, same invoice/amount/currency/method | Proposal allowed (201) | `main.py:93`, `test_integration.py::test_end_to_end_and_replay` |
| Original (earliest) capture | 409 | `test_separate_invoices_and_original_are_ineligible` |
| Equal amount, different invoices | 409 | same test |
| Different amount / currency / method / failed / equal timestamp | 409 | `test_different_payment_data_is_ineligible` |
| Already refunded | 409 on propose; replay of same proposal returns same refund | `main.py:154`, `main.py:170-174` |
| Other customer | 404, not listed | `test_other_customer_is_not_visible_or_mutable` |
| Payment changed after proposal | Approval 409 | `test_approval_rechecks_payment_data` |
| Several pending proposals for one payment | **Allowed**; only one can be approved (superseded by Feature 3 / D2) | `test_distinct_proposals_and_concurrent_approval` (pre-Feature 3) |
| Three or more captures on one invoice | Every later capture is individually eligible (superseded by Feature 3 / D1) | `main.py:93` (pre-Feature 3) |

### Current policy table (`ops_agent/policy.py`, `POLICY_VERSION = duplicate-capture-v3`)

| Evidence | Behavior | Reason code | Test |
|---|---|---|---|
| Exactly two captures, later one matches invoice/amount/currency/method | 201 new pending proposal, or 200 reuse of the existing one | `eligible` | `test_end_to_end_and_replay`, `test_concurrent_proposal_creation_reuses_one_pending` |
| Earliest capture, separate invoice, different method, equal timestamp | 409 | `no_matching_earlier_capture` | `test_two_capture_refusals_have_reason_codes`, `test_different_payment_data_is_ineligible` |
| Payment amount/currency differs from invoice | 409 | `payment_does_not_match_invoice` | `test_different_payment_data_is_ineligible` |
| Failed attempt | 409; does not count as a capture | `payment_not_captured` | `test_failed_attempt_does_not_count_as_a_third_capture` |
| Three or more successful captures on the invoice (D1) | 409, no proposal, manual review | `manual_review_multiple_captures` | `test_three_successful_captures_require_manual_review` |
| Target already refunded on a new request | 409 | `payment_already_refunded` | `test_approval_replay_survives_later_evidence_changes` |
| Earlier matching capture already refunded after a correction | 409, no additional refund | `original_already_refunded` | `test_corrected_capture_order_cannot_refund_both_payments`, `test_legacy_pending_cannot_refund_both_captures_after_reordering` |
| Other customer | 404, indistinguishable from missing | `not_found` | `test_other_customer_is_not_visible_or_mutable` |
| Existing pending proposal whose evidence changed (or has no fingerprint) | 409, not reused, nothing inserted; response names the proposal and `stale_reason` | `existing_proposal_stale` | `test_approval_refused_when_evidence_changes_but_stays_eligible`, `test_stale_proposal_recovery_through_invalidation` |
| Approval after evidence changed and now ineligible | 409, no refund, proposal stays pending | policy reason (e.g. `manual_review_multiple_captures`) | `test_approval_refused_when_third_capture_appears_after_proposal` |
| Approval after evidence changed but still eligible | 409, no refund | `proposal_stale` | `test_approval_refused_when_evidence_changes_but_stays_eligible` |
| Approval replay after the refund executed | 200, same refund | — | `test_approval_replay_survives_later_evidence_changes`, `test_concurrent_replay_of_same_proposal` |

## 2. Capability map against the guide

| Guide area | Status | Evidence / gap |
|---|---|---|
| §3 Backend: FastAPI + PostgreSQL + Alembic + seed | verified | Fresh migration to 0008, repeated seed and restore. Downgrade to 0007 and upgrade preserve the original receipt. |
| §3 Hosted / Ollama results, dataset v1.1, QLoRA pilot | partial | Ollama reports and sanitized validation archive verified. Original hosted report unavailable. No new scores. |
| §4 Modular layout (api/domain/services) | partial | `main.py`, `actors.py`, `oidc.py`, `policy.py`, `review.py`; case and run service in `investigations.py`, worker in `worker.py`. |
| §4 Durable runs + worker process | verified locally | PostgreSQL leases and crash recovery in `test_run_crash_after_proposal_commit`. |
| §5 Typed settings loader | verified | API and worker share provider settings, model validation and budget limits. The hosted CLI and smoke check require explicit opt-in. |
| §5 Doctor command | verified | `scripts/dev.ps1 doctor` checked loopback DB and migration head without inference. |
| §5 Local PostgreSQL / separate test DB | verified | Feature 2: `compose.yaml`, `scripts/dev.ps1`, `ops_agent` + `ops_agent_test` DBs; fresh setup, repeat seed, tests and restart drill run 2026-12-16. |
| §3 Backend integration tests (concurrency, replay, rollback) | verified locally | PostgreSQL races exercise two reviewers on one proposal and one key across two invoices. The losing transaction leaves no extra refund, receipt or decision event. See the [December 22 review](#post-handoff-review-2026-12-22). |
| §5 `.env.example` | verified | Includes runtime, test DB, provider and shared identity settings. |
| §5 Mock provider for app runtime | verified locally | `gateway.ScriptedModel` in worker plus separate scenario CLI. |
| §6 Domain policy module | verified | `ops_agent/policy.py` checks both captures on creation and approval. Policy v3 keeps v2 payment fingerprints compatible. |
| §6 Case / run / tool-event / audit / idempotency tables | verified locally | Migration 0003 adds audit and idempotency. Migration 0005 adds cases, runs and tool events. Migration 0006 protects proposal links and tool history. Migration 0007 pins run targets and protects provider reservations and outcomes. |
| §6 Proposal states | verified | `pending` → `approved` / `rejected` / `invalidated`, with `version`, `decision_reason`, `decided_by`, `decided_at` (Feature 3b). No `expired` state yet (no expiry policy defined). |
| §6 One pending proposal per payment | verified | Partial unique index `uq_refund_proposals_one_pending` (migration 0002); reuse returns 200 `reused: true` (Feature 3). |
| §6 Atomic approval with lock + recheck | verified | Lock order invoice → payment → proposal; eligibility + evidence fingerprint rechecked (Feature 3). |
| §6 Idempotency-Key, expected_version, reviewer identity | verified | Live role and workspace checked before key replay. Revoked reviewers receive 403, including through aliases. |
| §6 Workspace / tenant scoping | verified | `Customer.workspace_id`, membership and SQL predicates on every existing business route. Scoped case, activity, enqueue and run status routes tested. |
| §7 `/api/v1/*` contract, error envelope, health | partial | `/me`, payments, proposals, review and refunds under `/api/v1`; same handlers as legacy paths. Public health. Typed case/run responses, scoped activity and opt-in proposal pagination. Final error envelope remains. |
| §8 Provider-neutral contract | verified live | [Benchmark](live-benchmark.md) with hosted and local models. Product prompt v3, common two-tool contract, model attribution, latency and optional usage. Legacy experiment prompts preserved. |
| §8 Loopback-only local endpoint | verified locally | Validated HTTP loopback address, no environment proxy or redirect. One local turn in flight per database. |
| §8 Hosted calls explicitly enabled | verified live | `ALLOW_HOSTED_CALLS` and key required. Durable OpenAI runs also require selection, demo scope and shared reservation budget. |
| §9 Operator console (web/) | verified locally | Core paths, 6a, 6b, L2, provider controls and evaluation catalog checked in Edge and in hosted Linux CI. |
| §10 Identity / roles / OIDC | verified locally | Loopback personas, signed OIDC fixture, PKCE, Edge over local TLS, proxy and service grants. Real issuer, public certificate and ingress unverified. |
| §11 QLoRA diagnostic command | verified locally | `scripts/diagnose_qlora.py`, saved tokenizer, six policy probes and [report](evaluation.md). Runtime payloads were not recorded. |
| §12 Test matrix | partial | See Baseline. |
| §13 dev.ps1, CI, container, recovery drills | verified locally | Ruff, backend, Edge, packaged services, recovery, shared grant checks and worker alarms. The hosted Linux workflow passes. Alert delivery is unverified. |
| §15 Documentation and repeatable handoff | verified locally | [Architecture](architecture.md), [tour](demo.md), [operations](operations.md), [owner setup](owner-setup.md), [evaluation](evaluation.md), API and this log. Clean Windows install and walkthrough passed. |

## 3. Held-out boundary and safe test selection

Reserved material — **not opened, searched or imported during this work**:

- `benchmarks/v1.py` (held-out family definitions, per README) and the
  `benchmarks/` package generally. Tool policy also denied search there.
- `tests/test_benchmark.py` — README states it imports and accesses held-out
  definitions. Must never be collected.
- `scripts/run_scenarios.py --benchmark ...` CLI path, which lazily imports
  `benchmarks.runner` at `scripts/run_scenarios.py:247` (inside the CLI
  function, not at module import).

The original December 13 inventory did not open the private comparison.
Feature 8 examined the saved **validation** comparison under
`pilot-runs/qwen3-4b-qlora-v1.1/` for the authorized diagnostic. This
artifact contains no reserved split. The API serves a separate sanitized
derivative.

Static import check (import lines only):

| Module | Imports `benchmarks` at import time? |
|---|---|
| `scripts/run_scenarios.py` | No (lazy import at line 247 only) |
| `scripts/generate_sft_dataset.py`, `scripts/generate_sft_v11.py` | No |
| `scripts/agent_demo.py`, `scripts/check_model.py` | No |
| `tests/test_agent.py`, `tests/test_local_model.py`, `tests/test_integration.py`, `tests/test_sft_dataset.py` | No |
| `tests/test_training_pilot.py` | Three explicitly named offline utilities can run in the application environment. Tokenizer checks require the separate training environment. |
| `tests/test_sft_v11.py` | No direct benchmark import. Included in the Feature 5 safe suite. |
| `tests/test_evaluations.py` | No. The portable checks need neither private reports nor a training environment. |

Use the explicit development gate and disposable local Docker database.

```powershell
./scripts/dev.ps1 verify
```

Never run bare `pytest` against a remote `DATABASE_URL`. Since Feature 1,
`tests/conftest.py` blocks reserved imports and skips `test_benchmark.py`.

## 4. Preserved experimental artifacts

SHA-256 computed during the audit (nothing regenerated):

| Artifact | Tracked | SHA-256 | Note |
|---|---|---|---|
| v1.1 train JSONL (committed blob) | yes | `CA35FDE0…5A53B27` | Matches guide and `training/pilot_config.json`. |
| v1.1 validation JSONL (committed blob) | yes | `E3F2F53F…62CC927` | Matches guide and pilot config. |
| v1.1 train JSONL (working copy) | — | `6DB58A0A…11AE71D37` | Differs: `core.autocrlf=true` adds CRLF. **The pilot's hash check would refuse this checkout.** Fix candidate: `.gitattributes` with `*.jsonl -text`. |
| v1.1 validation JSONL (working copy) | — | `9AF05E7C…0439AFB0` | Same cause. |
| `pilot-runs/qwen3-4b-qlora-v1.1/adapter/adapter_model.safetensors` | **no** (ignored) | `E2C94680…6B778E1B` | Matches guide. Exists only on this machine. |
| `pilot-runs/qwen3-4b-qlora-v1.1/training.json` | no | `33A3B032…1AE0C9BA11C0E1` | `peak_allocated_bytes` 6,373,113,856 (6.37 GB), 36 global steps — consistent with guide. |
| `pilot-runs/qwen3-4b-qlora-v1.1/comparison.json` | no | `77E58E3C…7C7C97FD84` | Hash and sanitized projection verified in Feature 8. |
| `small-dev.json` | yes | `706C5974…427555DE4` | Historical Ollama report. |
| `small-smoke.json` | yes | `D00E1F7C…1B28B6C` | Historical Ollama report. |
| `small-dev-1024-no-think-schema.json` | yes | `C196EB6D…AD223A99B80` | Historical Ollama report. |
| `small-smoke-dup-1024-no-think-schema.json` | yes | `0B54ED77…D86DF5B` | Historical Ollama report. |

`pilot-runs/` is git-ignored, so the adapter and pilot reports are not in Git.

## 5. Baseline (audit, 2026-12-13)

- Python 3.13.5 in `.venv`; FastAPI 0.165, SQLAlchemy 2.1.9, psycopg 3.3.9,
  Alembic 1.20.1, pytest 9.2, openai 2.54.
- Node 22.19, Docker CLI present (daemon **not running**), Ollama installed,
  no native PostgreSQL.
- `pytest -q tests\test_agent.py tests\test_local_model.py tests\test_integration.py`
  → **32 passed, 14 skipped**. All 14 skips are integration tests needing
  `OPS_AGENT_TEST_USE_DEV_DATABASE=1`; not enabled because the only configured
  database is the owner's remote target and unattended tests must not write
  remotely.

## 6. Owner decisions

- **D1 — decided 2026-12-16:** an invoice with three or more successful
  captures goes to manual review; no proposal, reason
  `manual_review_multiple_captures`. Exactly-two-capture checks unchanged.
  Implemented in Feature 3.
- **D2 — decided 2026-12-16:** at most one pending proposal per payment,
  enforced by a PostgreSQL constraint; a qualifying repeat returns the existing
  proposal (not reported as new); never exposed outside scope; conflicting
  existing records stop the migration for an owner decision. Implemented in
  Feature 3.

## 7. Feature plan and progress

| # | Feature (guide milestone) | Status |
|---|---|---|
| 0 | Inventory, preserved baseline (M0) | done (this document) |
| 1 | Typed settings, local-only doctor, test collection guard (M0/M1) | **verified** |
| 2 | Local PostgreSQL via pinned container, disposable test DB, seed, `scripts/dev.ps1` (M1) | **verified** |
| 3 | Eligibility policy module, D1 manual review, D2 one pending proposal, stale-evidence approval, migration 0002 (M2, part) | **verified** |
| 3b | Reject, invalidate, expected_version, approval Idempotency-Key, append-only audit, fail-closed legacy proposals, migration 0003 (M2, rest) | **verified** |
| 4 | Identity and authorization: roles/capabilities, workspaces, local personas, shared mode fail-closed, legacy routes secured (M3) | **verified locally** — 132 tests passed; live IdP unverified |
| 5 | Cases, durable runs, worker with leases, two-tool gateway, mock provider and recovery (M4) | **verified locally** with mock investigations and recovery |
| 6 | Operator UI in `web/` (M5), Playwright, frontend checks | 6a and 6b verified locally through `77d0234`. Hosted CI pending. |
| L2 | Nullable API fields and run attribution before Feature 7 | Verified locally. Type-only contract assertions remain in `web/api.ts`. |
| 7 | Provider integration hardening (M6) | In 10826af, verified locally with contract fakes. Migration 0007. |
| 8 | Evaluation catalog and read-only QLoRA diagnostic (M7) | In `6992ca4`, verified locally with the requested glass console. |
| 9 | CI, container, recovery drills (M8) | Verified locally. Owner review and hosted workflow confirmation pending. |
| 10 | Handoff, owner checklist and repeatable demo (M9) | **Local demo verified.** Final owner review pending. |

## 8. Feature log

Entries are appended per feature: scope, changes, commands, pass/fail/skip,
blockers, next action.

### Feature 1 — typed settings, doctor, test collection guard (2026-12-13)

Scope: guide §5 configuration contract and doctor; §1/§12 safe test selection.

Changes:
- `ops_agent/settings.py` (new): `load_settings()` reads the process
  environment first, then `.env` via `dotenv_values` (no `os.environ`
  mutation, nothing loaded at import). Validates `APP_ENV`, `AUTH_MODE`,
  `MODEL_PROVIDER`, `ALLOW_HOSTED_CALLS`, `SMALL_MODEL_MAX_TOKENS`. Secrets are
  wrapped in `Secret` (repr `***`). `require_selected_provider()` fails with the
  missing setting names and never falls back. `openai` additionally requires
  `ALLOW_HOSTED_CALLS=true`. `runtime_problems()` makes shared mode fail closed
  (needs `oidc`, all OIDC settings, https issuer/redirect, strong
  `SESSION_SECRET`).
- `ops_agent/doctor.py` + `scripts/doctor.py` (new): prints setting presence
  (secret/URL values never shown), mode, database target class
  (unset/loopback/remote/invalid), provider status. Connects only to loopback
  services by default; remote DB needs `--connect-remote` (read-only
  `SELECT`); `--no-network` skips all checks. Distinguishes configured /
  connected / inference verified (never runs inference). Exit 1 on blockers,
  2 on invalid configuration.
- `tests/conftest.py` (new): blocks importing `benchmarks*` for the whole
  test session, never collects `tests/test_benchmark.py`, skips collecting
  `tests/test_training_pilot.py` when `transformers` is absent, and fails if a
  reserved module was imported during collection.
- `pyproject.toml`: `testpaths = ["tests"]`.
- `.env.example`: full configuration contract with safe defaults and empty
  secrets. The owner's `.env` was not read or edited.

Not changed (deliberately): `ops_agent/database.py` still calls `load_dotenv`
at import, because `ops_agent/local_model.py` reads `SMALL_MODEL*` from
`os.environ`. Moving the engine and adapters onto `load_settings()` is planned
for Features 2 and 7. `local_model.py`'s benchmark default of 500 tokens is
unchanged; the new product default (1024) applies only via the loader.

Commands and results:
- `pytest -q tests\test_settings.py` → 27 passed.
- `pytest -q tests\test_settings.py tests\test_agent.py tests\test_local_model.py tests\test_integration.py`
  (process `DATABASE_URL` overridden to a dead loopback address) → **59 passed,
  14 skipped** (same 14 DB-gated integration skips as baseline).
- `pytest --collect-only` (bare, same override) → 86 tests collected,
  `test_benchmark.py` excluded, no reserved import. `tests/test_sft_v11.py`
  imports do not reach `benchmarks` (it collected under the blocker).
  The full bare suite was not executed (outside this feature's scope).
- `python scripts\doctor.py` on this machine → exit 0, "configuration valid;
  not verified: database connection". `DATABASE_URL` is **remote** and was not
  contacted. `TEST_DATABASE_URL` unset. Local Ollama reachable with
  `qwen3:4b` listed, digest prefix `359d7dd4bcda` (matches guide), inference
  not run. OpenAI disabled (`ALLOW_HOSTED_CALLS` not true).

Cosmetic follow-up: the local provider reason in `ops_agent/settings.py` read
"Configured; not yet connected or inference-verified." (repetitive after
"configured."). Fixed at the start of Feature 2.

Blockers for next feature: the Docker daemon is not running; Feature 2 needs a
local PostgreSQL (Docker Desktop running, or an owner-approved alternative).

Next action: Feature 2 — pinned local PostgreSQL container on loopback,
disposable test database via `TEST_DATABASE_URL`, `scripts/dev.ps1`
(doctor/setup/start/test/stop), move `create_database_engine` onto the loader.

### Feature 2 — local PostgreSQL, dev script, health checks (2026-12-16) — VERIFIED

Scope: guide §5 (local PostgreSQL, separate test database), §13 (`dev.ps1`),
§7 health endpoints, §14 milestone 1 exit evidence.

Changes:
- `compose.yaml` (new): project `ops-agent-local`, container
  `ops-agent-postgres`, image `postgres:17.12-alpine3.25` pinned by index
  digest `sha256:af0fdbc877fc…8428` (read from the Docker Hub tag API on
  2026-12-16; not yet pulled). Port `127.0.0.1:55432` only (verified with
  `docker compose config`). Named volume `ops-agent-pgdata`. TCP healthcheck
  that only passes after init scripts finish. Required passwords fail fast if
  missing.
- `docker/postgres/init/10-ops-agent.sh` (new, LF endings verified): creates
  non-superuser role `ops_agent` owning `ops_agent` (demo) and
  `ops_agent_test` (tests); revokes PUBLIC access.
- `.gitattributes` (new): `*.sh text eol=lf` so the init script survives
  `core.autocrlf=true`.
- `scripts/dev.ps1` (new): `help, doctor, setup, start, test, stop, status,
  reset-demo`. Generates random local credentials once into `.env.postgres`
  (verified ignored by `.gitignore:2 .env.*`; refuses to write if not
  ignored). Sets `DATABASE_URL`/`TEST_DATABASE_URL` only for launched commands
  and restores the caller's values (verified: no leak into the shell). `test`
  points both URLs at `ops_agent_test`. `start` runs doctor, then uvicorn on
  127.0.0.1 in the foreground; does not reseed. `stop` preserves data.
  `reset-demo` requires typing the volume name.
- `ops_agent/database.py`: reads `DATABASE_URL` via `load_settings()`; no more
  `load_dotenv` at import. Adds `connect_timeout=5` and `pool_pre_ping`.
- `scripts/run_scenarios.py`: `main()` now calls `load_dotenv` itself so the
  local model adapter still sees `SMALL_MODEL*` from `.env` (CLI behavior
  preserved; import no longer has side effects).
- `ops_agent/main.py`: `GET /health/live` (no DB) and `GET /health/ready`
  (2 s statement timeout; 503 `database_unavailable` or `schema_not_at_head`;
  no error details).
- `tests/test_health.py` (new, 6 tests, no DB). `tests/test_integration.py`:
  new `test_readiness_tracks_real_schema_revision` (needs DB).
- `tests/test_sft_dataset.py`: DB test now uses a module fixture that accepts
  only a loopback `TEST_DATABASE_URL` (skips if unset, fails if remote).
- `README.md`: "Local PostgreSQL" section.

Behavior change to note: because `database.py` no longer loads `.env` into
`os.environ`, `OPS_AGENT_TEST_USE_DEV_DATABASE` placed in `.env` is no longer
honored by `training/pilot.py`, `training/qlora.py` and the dataset
generators; it must be set in the process (the guide forbids persisting it).
`DATABASE_URL` from `.env` still works everywhere via the settings loader.

Blocked / denied actions (not retried):
1. `docker pull postgres:17-alpine` — denied: pulling an external image needs
   the owner's explicit authorization. **Everything database-backed in this
   feature is unverified until the image can be pulled.** `dev.ps1 setup`
   would pull it implicitly, so it was not run.
2. Adding a shared `test_database_url` fixture to `tests/conftest.py` — denied
   (first version allowed the legacy opt-in to target a remote database).
   Side effect: the import lines of that edit were applied, so
   `tests/conftest.py` now has unused imports (`os`, `pytest`,
   `ops_agent.settings`). Harmless; further conftest writes were denied.
3. Reverting `tests/test_sft_dataset.py` to the legacy opt-in — denied
   (weakens isolation); replaced with the loopback-only fixture above.
4. Changing `reset-demo` to project-wide `down --volumes` — denied; it keeps
   the service-scoped `down --volumes postgres`.

Inconsistency left: `tests/test_integration.py` still uses the legacy opt-in
plus `DATABASE_URL`; `dev.ps1 test` sets both to the local test database, so
both styles hit only `ops_agent_test`.

Commands and results:
- `pytest -q -rs tests\test_health.py tests\test_settings.py tests\test_agent.py tests\test_local_model.py tests\test_integration.py tests\test_sft_dataset.py`
  (process `DATABASE_URL` = dead loopback address) → **66 passed, 20 skipped**
  (15 integration + 5 dataset replay tests need PostgreSQL).
- `docker compose ... config` with placeholder values → valid; loopback bind,
  pinned digest. Without values → fails with "run scripts/dev.ps1 setup".
- PowerShell parser: `dev.ps1` 0 errors; `Get-Help` renders.
- `dev.ps1 status` → "Local database not set up"; `dev.ps1 doctor` → exit 0.

Exit evidence still missing for milestone 1: fresh `setup` from an empty
volume, migrate + seed twice, `dev.ps1 test` with 0 DB skips, API
`/health/ready` 200 against the container, stop/start preserving data.

Next action: with owner approval to pull
`postgres:17.12-alpine3.25@sha256:af0fdbc8…` from Docker Hub, run
`.\scripts\dev.ps1 setup`, `.\scripts\dev.ps1 test`, start/stop drill, then
mark Feature 2 verified.

Update 2026-12-16 22:47: owner approved the pull. `docker pull` of the pinned
reference succeeded; Docker reported digest
`sha256:af0fdbc877fc571fd90e131fc083cd84b6ab35e2123a34192592c016cffb8428`,
matching `compose.yaml`. Running `.\scripts\dev.ps1 setup` was then denied
(the approval covered the pull only), so no container, volume or
`.env.postgres` exists yet. Feature 2 remains unverified pending owner approval
to run setup (creates the container/volume, installs deps into `.venv`,
migrates and seeds the local demo database).

Update 2026-12-16 22:50: owner enabled all actions. **Feature 2 verified.**

Fix found during verification: Windows PowerShell 5.1 turns native stderr into
a terminating error under `$ErrorActionPreference='Stop'`, so the first
`setup` aborted on the expected "no such volume" probe. `dev.ps1` now runs
expected-failure probes through `Invoke-Probe` and all native commands
(compose, pip, pytest, uvicorn) through `Invoke-Native`, which relax the
preference and check `$LASTEXITCODE` instead.

Also done: removed the unused imports left in `tests/conftest.py` by the
earlier partially denied edit (blocked item 2 above is now resolved).

Verification results (all on this machine, local container only):
- `docker pull` of the pinned digest → matched `compose.yaml`.
- `dev.ps1 setup` on an empty volume → volume, network and container
  created; healthy; `Database migrations applied.`; seed OK.
  `docker port` → `5432/tcp -> 127.0.0.1:55432` only. Role `ops_agent`:
  `rolsuper=f`, `rolcreatedb=f`; owns `ops_agent` and `ops_agent_test`.
  Schema `0001_simulated_refunds`. Counts customers/invoices/payments/
  proposals/refunds = 1/3/4/0/0.
- `dev.ps1 setup` a second time → same counts 1/3/4 (seed repeatable, no
  duplicates).
- `dev.ps1 test -PytestArgs tests\test_health.py,tests\test_settings.py,tests\test_agent.py,tests\test_local_model.py,tests\test_integration.py,tests\test_sft_dataset.py`
  → **86 passed, 0 skipped** (run twice, before and after the conftest
  cleanup). Afterwards: 0 leftover `ops_agent_*` schemas in
  `ops_agent_test`; demo DB still 4 payments, 0 proposals, 0 refunds.
- `dev.ps1 start` → doctor "ready for local use" (DATABASE_URL loopback,
  connected, at head); `GET /health/live` 200, `GET /health/ready` 200
  `0001_simulated_refunds`; `GET /payments` returned 4 records.
- Recovery drill (guide §13): stopped PostgreSQL with the API running →
  `/health/live` 200, `/health/ready` 503
  `{"status":"not_ready","reason":"database_unavailable"}`. Restarted
  PostgreSQL → `/health/ready` 200 without restarting the API
  (`pool_pre_ping`); data intact (1/3/4).
- API log reviewed: only `Readiness check failed (OperationalError).`; no
  URL, password or SQL.
- `.env.postgres` confirmed ignored (`.gitignore:2 .env.*`). Owner `.env`
  not read or modified. The remote `DATABASE_URL` was not contacted.

Not run: `reset-demo` (destructive; its `down --volumes postgres` scoping was
not exercised). `tests/test_sft_v11.py` and `tests/test_training_pilot.py`
were outside this feature's selection.

State left running: container `ops-agent-postgres` (healthy, loopback). API
stopped. Stop the database with `.\scripts\dev.ps1 stop`.

Next action: Feature 3 — domain policy module, proposal approve/reject
services with expected_version + Idempotency-Key, audit events, one-pending-
proposal constraint, migration 0002. Needs owner answers to D1 and D2 first.

### Feature 3 — eligibility policy, manual review, one pending proposal, stale approval (2026-12-16) — VERIFIED

Scope (owner instruction 2026-12-16): D1, D2, eligibility recheck at approval;
tests for three-capture manual review, concurrent proposal creation, stale
approval, approval replay and rollback; local PostgreSQL only. Not in scope:
reject endpoint, expected_version, Idempotency-Key, audit events (now row 3b).

Changes:
- `ops_agent/policy.py` (new): sole owner of eligibility. `evaluate()` returns a
  reason code (`eligible`, `payment_not_captured`,
  `manual_review_multiple_captures`, `payment_does_not_match_invoice`,
  `no_matching_earlier_capture`, `payment_already_refunded`). Order: not
  captured → three or more `captured` payments on the invoice → unchanged
  two-capture checks → already refunded. `evidence_fingerprint()` = SHA-256
  of policy version, invoice (id, customer, amount, currency) and every
  payment on it (id, amount, currency, method, status, UTC captured_at).
- `alembic/versions/0002_one_pending_proposal.py` (new): first counts payments
  with more than one pending proposal; if any, raises `MigrationBlocked`
  listing up to 10 payment IDs and changes nothing. Otherwise adds nullable
  `refund_proposals.evidence_fingerprint` and partial unique index
  `uq_refund_proposals_one_pending ON refund_proposals(payment_id) WHERE
  status = 'pending'`. Downgrade drops both (fingerprints lost; documented).
  A payment belongs to exactly one invoice and customer, so the index is
  per-scope by construction.
- `ops_agent/migration_errors.py` (new) and `scripts/migrate.py`: the blocked
  message is printed (it has no connection details); other errors still print
  only the exception type.
- `ops_agent/models.py`: fingerprint column and partial index on
  `RefundProposal`.
- `ops_agent/main.py`:
  - `lock_scoped_payment()`: scope check first, then `FOR UPDATE` on invoice,
    then payment (re-read). Approval then locks the proposal. Same order
    everywhere; the invoice serializes sibling-dependent eligibility.
  - `POST /refund-proposals`: 404 `not_found` outside scope; 409 with policy
    reason; existing pending proposal → 200 `reused: true` (no insert) if its
    fingerprint matches or is NULL (pre-0002), else 409
    `existing_proposal_stale`; new → 201 `reused: false`. `IntegrityError`
    backstop re-reads the winner if the index fires.
  - `POST /refund-proposals/{id}/approve`: replay of an executed refund
    returns it first (unchanged); then 409 `payment_already_refunded`,
    `proposal_not_pending`, policy reason, or `proposal_stale`; otherwise
    refund + `approved` in one commit.
  - Refusals: `{"detail": message, "reason": code}`; `detail` keeps the
    legacy shape. `is_duplicate()` kept as a compatibility wrapper.
- Agent tool output unchanged: `SavedProposal` ignores the new `reused`
  field, so prompts/tool results seen by models are identical for benchmark
  comparability. Surfacing reuse in agent runs belongs to Feature 5.
- `tests/test_integration.py`: replaced `test_distinct_proposals_and_concurrent_approval`
  (two pending proposals per payment, now forbidden) with
  `test_concurrent_proposal_creation_reuses_one_pending`; reworked the unique
  constraint test; added 10 tests (see policy table above, plus
  `test_failure_after_ledger_insert_rolls_back_everything`,
  `test_failed_proposal_insert_leaves_no_proposal`,
  `test_migration_0002_reports_conflicts_without_changing_records`).
- `scripts/dev.ps1`: native command output now goes to `Out-Host` so failures
  are visible even when the caller pipes output.
- `README.md`: policy paragraph updated.

Commands and results (local container only; remote DATABASE_URL untouched):
- `.\scripts\dev.ps1 test -PytestArgs tests\test_integration.py` → **25 passed**.
  First attempt: 1 failure in my new test (`DetachedInstanceError`, test
  bug); fixed.
- Race/stale subset `-k "concurrent or stale or third"` repeated 10 times →
  4 passed every run, 0 failures.
- `.\scripts\dev.ps1 test -PytestArgs tests\test_health.py,tests\test_settings.py,tests\test_agent.py,tests\test_local_model.py,tests\test_integration.py,tests\test_sft_dataset.py,tests\test_sft_v11.py`
  → **103 passed, 0 skipped**.
- `scripts\run_scenarios.py` and `--agent mock` against `ops_agent_test` →
  3/3 and 3/3 PASS (no benchmark split).
- Demo DB `ops_agent`: conflict pre-check 0; `scripts\migrate.py` → head
  `0002_one_pending_proposal`, index present; payments/proposals/refunds
  4/0/0 before and after.
- Conflict drill on a scratch DB `ops_agent_conflict_drill` (created and
  dropped): `scripts\migrate.py` exit 1 with "Migration
  0002_one_pending_proposal stopped: 1 payment(s) have more than one pending
  refund proposal: … No records were changed …"; revision stayed 0001;
  both proposals kept.
- 0 leftover test schemas.

Known limits / follow-ups:
- A stale proposal stays `pending` (no invalidate state yet); it blocks new
  proposals for that payment with `existing_proposal_stale` until a reviewer
  path exists (row 3b).
- Proposals created before 0002 have no fingerprint; they are reused and
  approved on the eligibility recheck alone.
- Behavior change for historical comparisons: a repeated proposal request
  now returns 200 with the same ID instead of inserting a second row.
  Benchmark grading code was not inspected (reserved); earlier reports
  predate this change.
- The owner's Neon database was not migrated or contacted. If it is migrated
  later and has duplicate pending proposals, 0002 will stop and list them.

Next action (after owner says "continue"): Feature 3b or Feature 4 per owner.

### Policy and review rows added by Feature 3b

| Situation | Behavior | Reason code | Test |
|---|---|---|---|
| Pending proposal without fingerprint (pre-0002) | Approval 409; reuse refused; invalidation allowed | `proposal_requires_fresh_review` | `test_migration_0002_reports_conflicts_without_changing_records` |
| Reviewer rejects | `rejected`, reason kept, version +1, audit event; no ledger change | rejection reason | `test_reject_preserves_record_and_allows_a_fresh_qualifying_proposal` |
| Reviewer invalidates a stale proposal | `invalidated`, stale reason kept, audit event | e.g. `proposal_stale` | `test_stale_proposal_recovery_through_invalidation` |
| Invalidate a proposal that still matches evidence | 409 | `proposal_still_valid` | same |
| After reject/invalidate, new request | 201 only if current evidence qualifies | policy reason otherwise | `test_invalidation_does_not_create_a_proposal_when_evidence_no_longer_qualifies` |
| `expected_version` differs | 409, nothing changes | `proposal_version_mismatch` | `test_expected_version_and_request_shape_are_enforced` |
| Decision on a non-pending proposal | 409 with current status and who decided | `proposal_not_pending` | several |
| Same key, same body | 200, stored receipt, `Idempotent-Replayed: true` | — | `test_idempotency_key_replays_and_rejects_changed_requests` |
| Same key, different body or proposal | 409 | `idempotency_key_reused` | same |
| Missing/invalid key, missing body, extra fields (actor, role) | 422, nothing changes | `idempotency_key_required` / validation | `test_expected_version_and_request_shape_are_enforced` |
| Two different keys race | one 200, one 409; one refund, one audit event | `proposal_not_pending` | `test_concurrent_approvals_with_different_keys_refund_once` |
| Approve races reject | exactly one terminal outcome; refund only if approve won | `proposal_not_pending` | `test_approve_versus_reject_race_has_one_outcome` (x5) |
| AUTH_MODE not `local_demo` | 401 on all review actions | `authentication_required` | `test_review_actions_fail_closed_without_local_demo_auth` |
| Legacy approved proposal | receipt visible via `GET /refund-proposals/{id}`; re-approval 409 | `proposal_not_pending` | `test_legacy_approved_receipt_is_preserved` |

### Feature 3b - reject, invalidate, version, idempotency, audit (2026-12-16) - VERIFIED

Scope (owner instruction 2026-12-16): finish the approval workflow before
identity. Rejection and invalidation that keep the record and reason; a fresh
proposal only when current evidence qualifies; expected-version check;
approval Idempotency-Key (same key + same body replays, changed body
conflicts); one refund even with different keys; audit events in the same
transaction; server-resolved reviewer context ready for Feature 4; legacy
pending proposals without a fingerprint fail closed; approved receipts kept.

Changes:
- `alembic/versions/0003_review_decisions.py` (new): status check adds
  `rejected`, `invalidated`; adds `version` (server default 1),
  `decision_reason`, `decided_by`, `decided_at`; creates `audit_events`
  (indexes on target and workspace/time; `BEFORE UPDATE OR DELETE` trigger
  raises "audit_events is append-only") and `idempotency_keys` (unique on
  workspace, actor, operation, key). No foreign keys into existing tables, so
  existing `TRUNCATE refunds, refund_proposals, ...` resets keep working.
  Downgrade refuses (MigrationBlocked, nothing changed) while any proposal is
  rejected or invalidated; otherwise drops the new tables/columns (audit and
  receipts lost - documented).
- `ops_agent/models.py`: new columns; `AuditEvent`, `IdempotencyKey`.
- `ops_agent/actors.py` (new): `Actor` (type, id, workspace, capabilities)
  and `resolve_reviewer()`. In `AUTH_MODE=local_demo` from a loopback client it
  returns the server-side persona `local-demo:reviewer` (workspace
  `local-demo`, capability `review`). Any other mode -> 401
  `authentication_required`. Headers and bodies never select the actor.
  Feature 4 replaces the resolver; the `Actor` shape stays.
- `ops_agent/errors.py` (new): `PolicyRefusal` with safe extra fields.
- `ops_agent/policy.py`: `staleness()` - no fingerprint ->
  `proposal_requires_fresh_review`; ineligible -> policy reason; fingerprint
  differs -> `proposal_stale`.
- `ops_agent/review.py` (new): lock helpers moved from `main.py`;
  `approve()`, `reject()`, `invalidate()`. Each locks invoice -> payment ->
  proposal, checks status then `expected_version`, writes state + version + 1
  + `AuditEvent` (and for approval the `Refund` and `IdempotencyKey` receipt)
  and commits once. The stored key is looked up after the locks, so a
  concurrent same-key request sees the committed receipt. A same-key race on
  different proposals is caught by the unique constraint and answered from the
  stored row. Denied attempts roll back entirely and store nothing, so a retry
  with the same key re-evaluates.
- `ops_agent/main.py`: server-generated `X-Request-ID` on every response
  (client value ignored), used as audit `correlation_id` and in error bodies;
  new routes `GET /refund-proposals/{id}`, `POST .../reject`,
  `POST .../invalidate`; approve now requires body `{"expected_version"}`
  (unknown fields -> 422) and `Idempotency-Key` (422 if missing/invalid).
  Proposal responses include `version`, `decision_reason`, `decided_by`,
  `decided_at`. Proposal creation no longer reuses a pending proposal without a
  fingerprint; it returns 409 `existing_proposal_stale` with `proposal_id` and
  `stale_reason`.
- `scripts/run_scenarios.py`: approval step sends `expected_version` and a
  fresh key. Agent tool output to models is unchanged.
- `tests/test_integration.py`: approve calls send version + key; replay tests
  share a key; Feature 3 legacy-migration test now expects fail-closed and
  recovery; 13 new tests (+4 extra race parametrizations). Fixture sets
  `app.state.auth_mode = "local_demo"` explicitly and resets with
  `TRUNCATE audit_events, idempotency_keys`.
- `README.md`: demo commands and review API.

Supersedes Feature 3 limits: stale proposals can now be invalidated;
pre-0002 proposals are no longer approvable or reusable.

Commands and results (local container only; Neon and saved reports untouched):
- `.\scripts\dev.ps1 test -PytestArgs tests\test_integration.py` -> **43 passed**
  on the first run.
- `-k "race or concurrent or idempotency"` (9 tests) repeated 10 times -> 0
  failed runs.
- All affected files (`test_health`, `test_settings`, `test_agent`,
  `test_local_model`, `test_integration`, `test_sft_dataset`, `test_sft_v11`)
  -> **121 passed, 0 skipped**.
- `scripts\run_scenarios.py` and `--agent mock` on `ops_agent_test` -> 3/3
  and 3/3 PASS.
- Demo DB `ops_agent` migrated 0002 -> `0003_review_decisions`; payments,
  proposals, refunds, audit, keys = 4/0/0/0/0.
- HTTP walkthrough on a scratch DB `ops_agent_walkthrough` (port 8001, dropped
  afterwards): no key -> 422 `idempotency_key_required`; version 5 -> 409
  `proposal_version_mismatch`; approve -> 200 receipt; same key/body -> same
  receipt; same key with version 2 -> 409 `idempotency_key_reused`; reject
  after approval -> 409 `proposal_not_pending` with `decided_by`; detail shows
  version 2 and the receipt; one refund; one audit row
  (`proposal_approved`, `local-demo:reviewer`, correlation id present).
- 0 leftover test schemas.

Known limits:
- Replayed receipts are equal JSON but key order may differ (stored as JSONB).
- Denied review attempts are not audited (only committed actions, as
  requested). Proposal creation is not audited yet (Feature 5 with runs).
- No `expired` state or idempotency-key retention job; the refund uniqueness
  constraint does not depend on stored keys.
- Reviewer/initiator separation needs real identities (Feature 4).
- Reserved benchmark code was not inspected. Anything in it that calls the
  approve endpoint without a body and key now gets 422.

Next action (after owner says "continue"): Feature 4 - identity and
authorization.

### Feature 4 — identity and workspace permissions (2026-12-17)

Scope: guide §§4, 6, 7, 10, 12 and §14 M3. Local implementation verified;
no real provider, staging or production readiness claim.

- `ops_agent/actors.py`, `ops_agent/main.py`: explicit loopback personas,
  server capability checks, workspace SQL predicates, `/api/v1/me` and
  matching v1/legacy handlers. Analyst: evidence/history + propose; reviewer:
  evidence/history + decisions; auditor: completed history only; local worker:
  evidence + propose only. Missing identity 401, missing permission 403,
  inaccessible objects 404. No client actor/role or IdP role grants access.
  Body limits and safe validation errors; denial logs contain request ID and
  reason, not credentials.
- `ops_agent/models.py`, `alembic/versions/0004_workspace_identity.py`:
  workspaces, memberships keyed by issuer/subject/workspace, expiring login
  sessions, staged customer backfill, nullable historical `created_by`.
  Unknown customers block migration. Lossy downgrade refuses; restore a
  pre-upgrade backup rather than discarding identity data. No demo member
  is provisioned for shared use.
- `ops_agent/review.py`: recheck session and membership under shared locks
  in the business transaction; keep those locks across uniqueness races via
  savepoints. Scope and reviewer separation precede receipt lookup. Same
  actor/key/request replays even across aliases; another reviewer cannot
  use that key to recover someone else's receipt. Role demotion or membership
  deletion denies replay. Unknown initiator in shared mode requires
  invalidation and fresh investigation, not fabricated provenance.
- `ops_agent/oidc.py`, `ops_agent/settings.py`, `pyproject.toml`: startup
  validation, HTTPS discovery, Authlib code grant + S256, state and nonce,
  RS256 via joserfc, issuer/audience/expiry checks, signed short-lived login
  cookie, rotated opaque session handle, server-side logout, same-origin +
  CSRF checks. Workspace is requested at login and verified against membership.
  `form_post` keeps authorization codes out of request URLs. No provider
  tokens or roles stored in login sessions.
- `ops_agent/demo.py`, `ops_agent/seed.py`, `ops_agent/agent.py`,
  `scripts/run_scenarios.py`, `scripts/generate_sft_dataset.py` and
  `scripts/dev.ps1`: scoped synthetic seeds, local worker tool calls,
  separate reviewer headers and loopback launcher without proxy headers.
  `README.md` and `.env.example` cover owner setup. No new ignore rules
  needed: `.env` and `.env.postgres` verified ignored and untracked.

Verification on local PostgreSQL (`ops_agent_test` isolated schemas):

1. Before edits `.\scripts\dev.ps1 test -PytestArgs tests\test_integration.py`
   -> **43 passed**. Initial regression run caught a 403 caused by the
   in-process test client's different peer and Host names; corrected and
   re-ran integration/settings/health -> **76 passed**.
2. `tests/test_integration.py` adds 11 tests including both route families,
   cross-workspace guesses, role changes, spoofing, legacy receipt upgrade,
   rollback on unknown customer, reviewer separation, revoked replay,
   session rotation/logout/expiry, CSRF, canary redaction, IdP outage and two
   reviewers racing (one success, one conflict, one refund and one audit).
   OIDC transport replaced locally; real generated RSA signatures and negative
   state/nonce/issuer/audience/expiry/signature checks. No external login.
3. Final `.\scripts\dev.ps1 test -PytestArgs tests\test_health.py,tests\test_settings.py,tests\test_agent.py,tests\test_local_model.py,tests\test_integration.py,tests\test_sft_dataset.py,tests\test_sft_v11.py`
   -> **132 passed, 0 failed, 0 skipped**, one Starlette TestClient HTTPX
   deprecation warning. Plain and `--agent mock` scenarios **3/3 each**.
4. `.\scripts\dev.ps1 setup`, `doctor` and `pip check` passed; demo 0003 ->
   0004, unchanged 4/0/0/0/0 payment/proposal/refund/audit/key counts.
   Live Uvicorn loopback read-only smoke: readiness, unauthenticated 401,
   all four personas and both payment paths verified. Temporary server stopped.
5. Pyright using `.venv` passed the identity/backend, migration and scenario
   modules. Wider selection still reports 14 diagnostics on unchanged lines:
   OpenAI parameters in `ops_agent/agent.py`, optional ORM lookups in
   `tests/test_integration.py` and mock call signatures in `tests/test_settings.py`.
   VS Code had `.venv-qlora` selected (missing app authentication imports);
   left it unchanged. Python 3.10 auth dependency resolution dry-run passed,
   not a Python 3.10 runtime test.

Unverified: live IdP/TLS/browser and proxy configuration, upstream account
revocation without local membership removal, deployment-specific DB grants,
future nested case/run permissions, reserved benchmark compatibility. No
Neon, hosted inference, training, benchmark collection or report changes.
Feature 5 subsequently authorized on 2026-12-17. Owner retains all Git writes.

### Feature 5 — durable scripted investigations (2026-12-17)

**Verified locally, guide M4.** Migration 0005 adds scoped cases, attempt
history, a partial unique active-run index, terminal protection and tool
events. `ops_agent/investigations.py` serves case creation, filtered queue,
detail, activity, enqueue and status through `main.py`. Status is derived
from the latest attempt and live proposal. Both direct and worker calls use
`review.propose`. Proposal creation is now audited in the same transaction.

`worker.py` and `gateway.py` use a scripted provider with no external calls.
The worker checks live membership, renews a token between short steps, and
persists evidence before accepting one proposal for a listed payment.
Failed, timed-out, blocked and successful negative results are distinguishable.
The tool transaction commits the proposal link before finalization.
See [reproduction and contract](investigations.md).

**Verification**

- Baseline 54/54 local integration tests. First 14 new tests passed. Four
  more cover concurrency and reuse, expiry, mid-run demotion and rollback.
- The subprocess test exits with code 72 immediately after proposal commit.
  The test advances lease expiry in SQL. A replacement worker linked the same
  proposal without a second dispatch. One pending proposal, zero refunds.
- The initial broad run had 144 passes and six replay failures. Added the new
  dependent tables to the isolated scenario reset in scripts/generate_sft_dataset.py.
  Before review, the following command (PowerShell, repo root) passed 150, failed 0,
  skipped 0 in 101.76 s. One Starlette TestClient HTTPX deprecation warning.

```powershell
.\scripts\dev.ps1 test -PytestArgs tests/test_health.py,tests/test_settings.py,tests/test_agent.py,tests/test_local_model.py,tests/test_integration.py,tests/test_sft_dataset.py,tests/test_sft_v11.py,--tb=short
```

- Ran scripts/run_scenarios.py with no arguments and with --agent mock under
  the dev script's isolated ops_agent_test override. Both passed 3/3.
- Ran `./scripts/dev.ps1 migrate` against the local Docker demo. Verified
  0004 to 0005 with unchanged counts. Empty and populated upgrades, guarded
  downgrade and terminal immutability exercised in disposable schemas.

**Limits and next action**

The mock uses up to 100 scoped payments and ignores free-text instructions.
No natural-language judgment is demonstrated. Lease renewal occurs between
bounded mock calls. Long provider calls need independent heartbeat and
cancellation support. Production load testing, final error envelope, live OIDC,
TLS, browser tests, external adapters and deployment remain separate work.
No live calls, benchmark collection or training. Static type checks were
not rerun. Stop before Feature 6 and leave all Git writes to the owner.

### Feature 5 review follow-up — 2026-12-17

**Scope.** All eight review findings addressed. No Feature 6 changes.
The [API contract](investigations.md) is the handoff for the next agent.

| Finding | Implementation and verification |
| --- | --- |
| Worker blocked on invoice | Worker lock and statement timeouts use the remaining lease and deadline. PostgreSQL 17 also has a transaction timeout. An independent invoice lock outlived a short real lease while a second customer completed. A fresh claim then finished the first run. |
| Inconsistent charges | Script compares each capture with invoice currency and total. Currency, partial amounts and multiple targets require clarification. Exactly 100 payments can be listed. 101 fails closed. |
| Recovered negative | Fresh evidence is compared under parent locks before finalization. Adding a capture after an interrupted list yielded clarify with evidence_changed. |
| Stale pending proposal | blocking_proposal_id and stale_reason survive refusal separately from proposal_id. Tested 409 until human invalidation and success on the next attempt. |
| Historical integrity | Migration 0006 backfills derived provenance keys. Composite foreign keys reject cross-customer links and subsequent reassignment. Tool rows are immutable and cannot be added to terminal attempts. Populated migration round trip verified. |
| Activity | Ordered event assertions cover attribution and the terminal-only auditor feed. Exposed details use an allowlist. |
| Admission | A transaction advisory lock serializes workspace counts and inserts. Both configurable limits were tested with concurrent requests, retry while full and capacity release. Two workers also claimed independent attempts and shared one eligible pending proposal. |
| Handoff | Section 1 distinguishes the compatibility CLI from the durable API and worker. Updated the full plan, README and investigation guide. |

**Local migration.** Ran `./scripts/dev.ps1 migrate` on the Docker demo.
Before and after counts were four payments, zero proposals, refunds, cases
and runs. No hosted database or paid model. The only demonstration of
shared identity used the existing simulated provider. No production load
test, external provider integration, browser verification or type-check run.

**Verification.** The initial full pass was 162/162. After the final locking
change and settings test, the focused command below passed 31 with 81
deselected. Use the seven-file selection above for the entire safe suite.

```powershell
./scripts/dev.ps1 test -PytestArgs tests/test_settings.py,tests/test_integration.py,-k,test_run,--tb=short
```

Final seven-file rerun passed **163 tests**, including 84 PostgreSQL
integration tests. Zero failed or skipped. Runtime 117.66 seconds. One
existing Starlette TestClient HTTPX deprecation warning. No new scenario
run during this follow-up. Stop for owner review before Feature 6.

### Feature 5 — VS Code Copilot correction batch (2026-12-17)

The independent review found gaps after the 163-test run. This entry
supersedes the earlier assessment that all eight findings were closed.
Changes are application-only on schema `0006_run_integrity`. No old
attempts, evidence, proposals or audit history were rewritten.

- `ops_agent/gateway.py`, `worker.py`: compare the stored projection under
  parent and payment locks before positive dispatch as well as decisions.
  A changed amount or new candidate blocks creation and reuse. An existing
  committed effect still takes the recovery path. Invalid decision/reason
  pairs fail closed. On ineligibility, link a unique relevant stale proposal
  even if no tool call occurs. Without a target use listed invoices with a
  pair of payments; multiple stale matches require clarification. No arbitrary
  customer-wide link. A linked pending record blocks retry until reviewed.
- `ops_agent/models.py`, `investigations.py`: ORM inserts use the actual
  database clock for audit events, run creation and deadline, rather than the
  start of a possibly overlapping authentication transaction. Activity checks
  the cursor's position after permission filtering. Restart on 409
  `activity_changed` instead of skipping earlier, newly linked history.
- `ops_agent/main.py`, `investigations.py`, `review.py`: OpenAPI response
  models, opt-in filtered proposal pages on both aliases, no per-row receipt
  lookup on lists, and evidence-reader-only invoice, linked cases and stored
  fingerprint on detail. The original plain list and human approval boundary
  are preserved. See [contract](investigations.md).
- `tests/test_integration.py`: 13 additional cases, including an interrupted
  positive, stale blockers, overlapping retry and late-linked event pages.

**Verification** (loopback test database, disposable schemas, scripted mocks):
initial regression selection 10 failed / 10 passed, then focused run 43
passed. Additional history selection 1 failed / 2 passed before cursor
validation, then 6 passed. No skips. Final command from the repo root:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
.\scripts\dev.ps1 test -PytestArgs @('tests\test_health.py','tests\test_settings.py','tests\test_agent.py','tests\test_local_model.py','tests\test_integration.py','tests\test_sft_dataset.py','tests\test_sft_v11.py','--tb=short','-p','no:cacheprovider')
```

**176 passed, 0 failed, 0 skipped** in 137.90 s (97 integration). One existing
Starlette HTTPX warning. `scripts/run_scenarios.py` plain and `--agent mock`
each passed 3/3 under the dev script's `ops_agent_test` override. Generated
OpenAPI confirmed typed responses and proposal query parameters. Pyright on
the six changed application modules: 11 initial worker diagnostics, now zero.
Integration test file still has nine pre-existing optional-value diagnostics
outside the new tests. No live OIDC, browser, hosted calls, production load,
training or benchmark verification. Activity ranking cost on long histories
has not been measured. Historical snapshots are not backfilled.

**Next safe action:** owner review of these changes and the
[updated API](investigations.md); wait for explicit Feature 6 approval.

### 2026-12-18 — Codex, backend CI before Feature 6

- Added `.github/workflows/backend.yml` and `.github/backend-constraints.txt`
  for pull requests, main pushes and manual dispatch. Read-only checkout,
  SHA-pinned actions, local-environment package constraints, Python 3.13.5
  and pinned PostgreSQL 17. The runner generates temporary database credentials.
- Added `scripts/verify_backend.py` and `scripts/dev.ps1 verify` to share
  the seven-file selection, skip guard and plain and scripted scenario runs.
  Initial script invocation failed to import the scripts package in two tests.
  Switched both entry points to module mode. Fixed two shell lint warnings.
- Updated AGENTS.md, README.md, OPS_AGENT_BUILD_GUIDE.md,
  docs/implementation-status.md and docs/investigations.md. Playwright
  belongs in Feature 6 with isolated roles, reload and exactly-once checks.
- Final local `./scripts/dev.ps1 verify` passed 176 tests in 146.12 seconds,
  zero failures or skips, one existing Starlette HTTPX deprecation warning.
  Plain and mock scenarios each passed 3/3. Six manual negative guard checks,
  pip check, actionlint 1.7.9 with ShellCheck and git diff --check passed.
- Hosted Linux installation and execution remain unverified. Check the first
  GitHub run after owner publication. No remote database, paid inference,
  held-out collection, UI implementation or Git writes. Stop for owner review.

### 2026-12-18 — Codex, Feature 6 operator console

- Added web/ React + TypeScript sources, CSS, npm manifest and lockfile,
  Vite config, HTML and Playwright tests. Case filters and navigation use
  URL fragments. The browser reconnects to a saved run, polls with backoff
  and pauses on hidden tabs. Review uses the live proposal version and a
  per-actor approval key. Errors reload the record before another decision.
- ops_agent/main.py serves the built UI at /console/ and reports demo mode.
  ops_agent/oidc.py supports a fixed console return path. No arbitrary redirects.
  ops_agent/investigations.py exposes customer alias and latest run state.
  No change to eligibility, approval or database schema.
- scripts/browser_checks.py, scripts/dev.ps1 browser and web/console.spec.js
  exercise temporary PostgreSQL schemas with Uvicorn and a delayed scripted
  worker. Updated .github/workflows/backend.yml for Node, build and Chromium.
  .gitignore excludes generated outputs. Updated AGENTS.md, README.md,
  OPS_AGENT_BUILD_GUIDE.md, docs/investigations.md and the resume checkpoint.
- Baseline 97 integration tests passed. Corrected a TypeScript empty response,
  font import and Edge discovery during setup. Final ./scripts/dev.ps1 verify
  passed 176 tests with no skips and both scenario modes 3/3. Final
  ./scripts/dev.ps1 browser passed type checking, build and 3/3 Edge flows
  covering approval replay and competing reviewers, separate invoices and
  rejection. Checked reload, role restrictions, 390/1440 overflow, search,
  temporary API failure and simulated session loss. Actionlint passed.
  Existing Starlette HTTPX deprecation and Vite ignored Lucide client
  directives remain warnings. Local API returned ready and /console/ HTTP 200.
- Limits include client-side aggregation across queue pages, partial keyboard
  testing, no live OIDC or hosted CI verification. Evaluation catalog deferred
  to Feature 8. Review this feature and prior unstaged CI files before any
  Feature 7 work. Owner handles staging, commits and pushes.

### 2026-12-18 - VS Code Copilot, Feature 6a

- H1: `web/main.tsx` captures confirmation data on selection. A changed
  proposal, payment, amount, currency, version, evidence, state or action set
  discards the open dialog. POST and approval key use the captured target.
- H2: `ops_agent/main.py`, `ops_agent/review.py`, `web/api.ts` and
  `web/main.tsx` expose and show immutable receipt money in detail and history.
  Both route families use a scoped outer join; a two-refund integration
  regression verifies one SELECT per history page. Current payment is separate.
- H3: detail adds `current_evidence_version`, `stale_reason` and `review_actions`
  for evidence readers. Stale pending is distinct from approvable. No change
  to mutation bodies, transactional authorization, version checks, policy or
  replay. Reinvestigation after invalidation can create a new qualifying
  proposal; three captures instead require clarification and no proposal.
- M1: `scripts/verify_backend.py` rejects nonblank `PYTEST_ADDOPTS` before
  pytest starts. It checks deselection, collection/runtime skips, passing
  calls per required module and completion of all collected items. The seven
  explicit paths and reserved import guard are unchanged. No fixed test count.
- Regressions: `tests/test_integration.py`, `tests/test_settings.py`,
  `scripts/browser_checks.py` and `web/console.spec.js`. A temporary file
  signals a fixture correction to Python; no browser DB credentials or new
  HTTP test endpoint. The tests check request URL/body and persisted receipts,
  rival approval with and without refresh, CAD 29 -> CAD 49 replacement,
  a corrected USD 49 payment with the original CAD 29 refund, and a changed
  sibling capture with the same proposal version (409, reload, direct view,
  invalidation and retry).

Reproduce from the repository root with Docker Desktop running, the existing
application environment, installed console dependencies and Edge. Use a clean
PowerShell session. `CI=true` preserves the existing preview screenshots.

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
.\scripts\dev.ps1 verify
.\.venv\Scripts\python.exe -B -m pytest --collect-only -q -p no:cacheprovider tests\test_integration.py
$env:CI = 'true'
.\scripts\dev.ps1 browser
```

Expected negative control, in a separate PowerShell process (exit 1, before
collection or scenarios; no filtered green run):

```powershell
$env:PYTEST_ADDOPTS = '-k test_migration_and_repeatable_seed'
.\scripts\dev.ps1 verify
```

Results: 184 passed, 0 failed, 0 skipped in 128.53 s, including 98 PostgreSQL
tests. Plain and mock scenarios each 3/3. TypeScript, Vite and 5/5 Edge
workflows passed (0 failed/skipped). Filtered gate exited 1 as required.
Both OpenAPI families checked. Pyright reported zero diagnostics in the four
changed application/harness modules; 12 existing diagnostics remain in the two
test files outside new lines (9 integration, 3 settings). Starlette HTTPX
deprecation and Vite ignored Lucide directives remain warnings. Hosted Linux,
clean installation, live OIDC/TLS, full accessibility and production load
were not verified. No reserved evaluation, training, remote DB or paid calls.

## 2026-12-18 — Feature 6b verified locally, awaiting owner review

- web/api.ts and web/main.tsx recheck shared identity, handle access loss
  and logout failures, restore dialog focus, retain queue filters and compare
  invoice totals and method groups without exposing payment credentials.
- scripts/browser_checks.py and web/console.spec.js hold the mock through
  reload and synchronize two independent contexts using the same demo reviewer.
  The first runs exposed an ambiguous Running locator and a wait that included
  the denied analyst. Scoped the locator to the heading and wait to reviewers.
  The race returned 200/409 with one approval event and one refund. Dropping
  the response after success and double-clicking produced one POST and receipt.
- Updated AGENTS.md, OPS_AGENT_BUILD_GUIDE.md, README.md,
  docs/investigations.md and docs/implementation-status.md for handoff.
- Reproduce with `./scripts/dev.ps1 verify` and `./scripts/dev.ps1 browser`.
  184 backend tests passed in 166.14 s. Plain and mock scenarios each 3/3.
  TypeScript and Vite passed. Reused that build for the corrected harness
  rerun with CI=true, 7/7 Edge scenarios passed. Starlette HTTPX and Lucide
  warnings remain. Shared identity responses were mocked. Live OIDC, hosted
  Linux and load testing remain unverified. Prior Python diagnostics were
  not reassessed. Review the diff before L2 or Feature 7. No Git writes.

## 2026-12-18 — Codex follow-up to Copilot's 6b review

Codex implemented the original 6b changes and these corrections on dd5e86b.
- web/api.ts and web/main.tsx distinguish expiry, lost workspace access and
  refused actions. Sign-out hides the workspace and checks identity before
  posting. Shared tabs close dialogs on visibility changes. Codex chose an
  eight-second timeout for identity/logout and a one-minute visible check.
- Screen-local notices prevent late responses leaking across navigation.
  Focus moves to the updated proposal after decisions or target changes.
  Pending reviews show first-linked-case evidence when available, target
  invoice matches and second-level timestamps. Current case references
  preserve Activity filters. Eligibility and refund processing are unchanged.
- web/console.spec.js checks populated shared sessions, changed accounts,
  delayed denials, timeout, keyboard focus, mixed evidence, Activity return,
  original enqueue ID, lost-response receipt identity and audit count.
  The delayed navigation test timed out attempting to click behind a modal.
  It now navigates by URL while the request is outstanding.
- Updated README.md, OPS_AGENT_BUILD_GUIDE.md, docs/investigations.md,
  docs/implementation-status.md and the ignored CODEX-JOURNAL.md.
- Reproduce with ./scripts/dev.ps1 verify and ./scripts/dev.ps1 browser.
  Backend 184 passed in 178.50s, plain and mock scenarios 3/3 each.
  TypeScript and Vite passed. After the navigation test correction the
  isolated browser harness reused that build and passed 7/7 in Edge.
  Existing Starlette and Lucide warnings remain. Identity responses were
  simulated. Live OIDC, hosted Linux, screen readers and the full idle
  interval were not tested. Re-review before L2 or Feature 7. No Git writes.

## 2026-12-18 — Codex second 6b correction pass

- web/api.ts and web/main.tsx ignore stale authentication side effects
  before clearing credentials. The console retains the original session
  binding for explicit logout after revocation. Shared-tab return restores
  focus to the refreshed decision only on the same verified route.
- Missing target evidence hides approval while keeping other permitted
  actions. Ask an analyst to investigate. Sibling case links retain the
  originating queue and query. No backend policy or migration changes.
- tests/test_integration.py checks post-revocation logout and replacement
  session rejection. Two distinct fake-provider reviewers produced 200/409,
  one approval event for the winning actor and proposal, one idempotency
  record and one ledger entry matching the full successful receipt.
- web/console.spec.js exercises stale and current 401s, revoked access,
  focus after rival approval and replacement, absent evidence and real
  reused cases with reload, Back and Forward. The browser race uses the
  same demo reviewer. Race and lost-response tests now match event actor
  and target plus the complete receipt. Earlier checks counted events only.
- Updated OPS_AGENT_BUILD_GUIDE.md, README.md, docs/investigations.md,
  docs/implementation-status.md and the ignored CODEX-JOURNAL.md.
- ./scripts/dev.ps1 verify passed 185 tests in 176.23 seconds, plus 3/3
  plain and 3/3 mock scenarios. ./scripts/dev.ps1 browser passed TypeScript,
  Vite and 7/7 isolated Edge scenarios with CI=true.
  The isolated harness passed 7/7 again after adding both logout response
  orders and simulated-clock idle revocation. Browser identity was mocked.
  Existing Starlette and Lucide warnings remain. Live OIDC, Linux CI and
  screen readers remain unverified. Review before authorizing L2 contract
  and model attribution work. Feature 7 on hold. No staging or commits.

## 2026-12-18 — VS Code Copilot final Feature 6b corrections

- Fixed authentication response ownership across dependent loads in
  web/api.ts and web/main.tsx. A stale proposal, case, run, event or page
  request now stops before publishing authentication state or starting its
  next request. A current denial still conceals the workspace.
- Preserved original-session logout intent in memory across a failed
  "End original session" attempt, while a fresh revoked page load offers a
  safe workspace sign-in path instead of persisting or guessing a CSRF token.
- Kept proposal review actions during a recoverable linked-evidence outage.
  Approval remains unavailable without the target payment; authorized reject
  and stale invalidation remain visible. Backend eligibility and mutation
  checks are unchanged.
- Strengthened web/console.spec.js for the obsolete proposal-to-case chain,
  original-session retry, revoked reload, 503 evidence outage and an actual
  replacement proposal ID. The existing reused-case, focus, replay and
  exactly-once browser checks remain in the suite.
- First browser rerun exposed a test-only expected logout count mismatch
  (expected 8, actual 7 because a paused interception bypasses the counting
  route); corrected the assertion. No application failure.
- Verification on local disposable PostgreSQL:
  `./scripts/dev.ps1 verify` equivalent from a dotenv-free temporary copy:
  185 passed, 0 failed, 0 skipped in 153.07 s, with 3/3 plain and 3/3 mock
  scenarios. One existing Starlette deprecation warning.
- Console: TypeScript and Vite production build passed; all seven Edge
  scenarios passed in the isolated browser harness. The run covered
  replacement, stale evidence, lost response, reviewer overlap, revoked
  identity, delayed responses, missing evidence and filtered reused cases.
  Existing Lucide use-client bundling warnings remain.
- Unverified: live OIDC, hosted Linux Actions and real screen-reader speech.
  L2 nullable API contracts and model attribution remain separate before
  provider integration. Large-queue/polling optimization stays deferred until
  measured. Feature 7 remains on hold. No staging, commits or pushes.

## 2026-12-18 — VS Code Copilot identity/data ownership correction

- Separated `/me` response ordering from the session/data generation in
  web/api.ts. A successful identity check for the same session no longer
  invalidates an active proposal, queue, case or investigation request.
  Current authentication denial still clears CSRF state and conceals data.
- Added a local AbortController for each Screen load. Manual refresh,
  navigation or concealment cancels that screen's identity and dependent
  requests; an unrelated successful `/me` cannot strand its loading state.
- App and Screen identity handlers now distinguish `StaleIdentity`: the App
  ignores obsolete identity results, while a still-mounted Screen retries
  its identity/load pass. Real session invalidation still abandons data.
- Added web/console.spec.js regressions for an active proposal released after
  a newer idle `/me`, a late older successful `/me` after manual refresh and
  a held investigation poll that continues to a third request after the idle
  check. Obsolete 401 and proposal tests now accept intentional cancellation.
- Verification: `npm run build` passed with TypeScript and Vite. Existing
  Lucide use-client warnings remain. Isolated backend gate: 185 passed,
  0 failed, 0 skipped in 66.82 s; plain and mock scenarios 3/3. All seven
  Edge workflows passed in the isolated harness, including the new overlaps.
- Live OIDC, hosted Linux and physical screen-reader output remain untested.
  L2 and Feature 7 remain held. No staging, commits or pushes.

## 2026-12-19 — Codex Feature 6b delayed response bodies

- Fixed `web/api.ts` so completed headers alone cannot authorize a result.
  Recheck session ownership, screen cancellation and identity ordering after
  JSON settles, before accepting data, raising a failure or clearing CSRF.
  A current denial still takes effect with an unreadable body. Malformed
  successes report a generic error without echoing the response.
- Added `web/response-body.spec.js`. The first 13 tests reproduced 10 failures
  before the fix, with 3 passing controls. The final 15 tests cover older
  identities, delayed errors, broken or malformed bodies, cancellation,
  session changes and same-session progress. The suite runs once per full
  browser harness invocation and also runs independently.
- Extended `web/console.spec.js` to deliver idle 401 headers before a manual
  refresh and finish the body afterward. The refreshed reviewer can still
  open and dismiss the correct confirmation without submitting an approval.
- Updated `AGENTS.md`, `OPS_AGENT_BUILD_GUIDE.md`, `README.md`,
  `docs/investigations.md`, `docs/implementation-status.md` and the ignored
  `CODEX-JOURNAL.md` with the contract, reproduction steps and handoff.

Verification from the project root

- `npm.cmd --prefix web test -- response-body.spec.js --workers=1` passed
  15/15. Repeating the suite three times with `--repeat-each=3` passed
  45/45. `npm.cmd --prefix web run build` passed TypeScript and Vite.
- Reproduce the full gates with `./scripts/dev.ps1 verify` and
  `./scripts/dev.ps1 browser`. This run used their local database helper
  and the same Python gates from temporary source copies excluding the
  project .env, with the current web build and specs. Backend 185 passed,
  0 failed, 0 skipped in 154.30 s. Plain and mock scenarios each passed
  3/3. Edge passed 7/7 workflows alongside the 15 client tests.
- Codex self-review included a separate one-off Edge run against a synthetic
  loopback HTTP server. Nine superseded streams (same and changed identities,
  401, 403, 503, malformed and interrupted bodies) preserved review access
  with no reloads or expiry events. A current malformed 401 hid approval
  and showed sign-in. No page errors. Existing Starlette and Lucide warnings
  remain. Git whitespace checks passed with line-ending notices.

Next safe action is owner review, including the new untracked test file.
Live OIDC, hosted Linux CI and screen-reader speech were not tested. L2
nullable fields and model attribution stay separate before provider work.
Feature 7 remains on hold. No staging, commits or pushes.

## 2026-12-19 — VS Code Copilot ignore hygiene

- Expanded `.gitignore` for local editor/IDE state, OS metadata, temporary
  files, logs, generic caches and Playwright/Vite report artifacts.
- Kept source, tests, lockfiles, migrations, `.env.example` and shareable VS
  Code `extensions.json`, `settings.json`, `tasks.json` and `launch.json`
  visible. The real `web/response-body.spec.js` remains tracked.
- Verified the expanded rules do not hide tracked files required for CI or
  setup. No staging, commits or pushes.

## 2026-12-19 — L2 model attribution and nullable API fields

Base `77d0234` on main. The existing Copilot ignore changes remain separate.
The owner authorized the next step toward Feature 7. L2 covers run identity
and the console contract. No new provider, dependency or database migration.

- `ops_agent/models.py`, `ops_agent/gateway.py` and `ops_agent/worker.py`
  share the scripted model ID and the existing column limit. Scripted turns
  report their own ID. The worker stores the latest valid report under its
  lease and membership checks. Missing or invalid reports preserve an
  earlier observation. The requested model remains unchanged.
- `ops_agent/investigations.py` derives the run label from its stored provider.
  `ops_agent/main.py` publishes the queue default through `/api/v1/console-config`.
  The server still rejects client-supplied model IDs and non-mock providers.
- `web/api.ts`, `web/main.tsx` and `web/style.css` separate the default from
  run metadata, distinguish missing reports during and after a run, and
  handle null or omitted review fields. `web/tsconfig.json` includes the
  type-only nullable assertions in tracked `web/api.ts`.
- `tests/test_integration.py` and `web/console.spec.js` exercise attribution
  under delayed, missing, malformed, differing and oversized reports, lease
  loss, revocation, recovery and restricted evidence. Documentation updated
  in `AGENTS.md`, the build guide, README and both files in `docs/`.

Verification from the project root

- Reproduce with `./scripts/dev.ps1 verify` and `./scripts/dev.ps1 browser`.
  Used the scripts' local database helper and the same Python gates from
  temporary copies excluding the project .env. Ran the existing web
  dependencies, current browser specs and built app against disposable
  local PostgreSQL schemas. Backend **193 passed**, 0 failed, 0 skipped
  in 115.33 s. Plain and mock scenarios each passed 3/3.
- Edge passed seven database workflows, one synthetic attribution test
  and 15 response ownership tests. These include active reload, concurrent
  approval, lost response and single-refund checks. The distinct-reviewer
  race remains a PostgreSQL test. The alternate provider is a browser
  fixture only.
- `npm.cmd --prefix web run build` passed. The compile-only additions left
  all ten previously tested assets byte-identical. In memory, narrowing
  four nullable fields broke type checks as expected. The seven Pydantic
  response shapes checked separately were assignable to the client types.
- A separate synthetic Edge check exercised all six run states, missing
  default configuration and non-string activity reasons. Eight viewport
  widths from 320 to 1440 px had no horizontal overflow. Fixed a wrapping
  provider label and checked the final layout. Git whitespace checks passed.
  Existing Starlette and Lucide warnings remain.

Next safe action is owner review; no new untracked implementation file is
required. Historical rows retain the older worker's assigned IDs. Verifying a
model revision independently requires more than its reported name. Live
OIDC, hosted Linux CI and live inference remain unverified. Feature 7
provider integration follows review. No staging, commits or pushes.

## 2026-12-19 — Feature 7, optional investigation providers

The owner authorized Feature 7 after L2. Base `77d0234` includes 6b. Preserve
the earlier working-tree changes and the Copilot correction that keeps the
nullable contracts in `web/api.ts`. The new runtime and migration are
untracked until the owner stages them.

### Scope and decisions

- `ops_agent/providers.py` uses the existing OpenAI and local request
  builders with product prompt `investigation-v2`. Durable investigations
  send a fixed request and a validated projection of scoped payment facts.
  The independent CLI and evaluation prompt have not been replaced.
- `ops_agent/settings.py`, `doctor.py`, `agent.py`, `local_model.py`,
  `.env.example` and the CLI scripts cover explicit hosted enablement,
  bounded settings, local model checks and loopback restrictions.
  The hosted CLI, smoke check and live experiments require explicit
  authorization and have separate usage limits.
- `0007_run_providers.py`, `models.py`, `investigations.py`, `main.py`,
  `worker.py` and `gateway.py` pin provider, model, requested revision and
  prompt. Each external turn requires a committed reservation and permits
  one outcome. A worker may resume after a committed list or reconcile a
  linked proposal. An uncertain external request cannot be replayed.
  The isolated data reset helper includes the new table.
- The console shows available provider choices, an explicit billable-call
  checkbox, requested revision, timings, usage and recovery hints. A
  permission change or expired claim prevents a late result from writing
  tool effects. Reviewer approval and eligibility remain backend-owned.
- Budget defaults are ten hosted calls per rolling day per database and
  two calls per investigation. This is a call-count ceiling. The limit
  includes failed requests. One local inference reservation may be active
  at a time. No dependencies were added.

### Verification and self-review

Reproduce from a configured checkout with `./scripts/dev.ps1 verify`
and `./scripts/dev.ps1 browser`. Used their local database helper and
Python gates from temporary source copies excluding the project .env,
with the workspace web build, specs and existing dependencies.

- Final backend run passed **232/232** in 72.97 s with no skips. Plain and
  mock scenarios each passed 3/3. Covered upgrades and safe downgrade,
  immutable targets and call records, synthetic-only scope, disabled
  settings, malformed output, truncation, timeouts, redirects, stale
  workers, mid-call revocation, budget contention, local slot contention,
  off-list payments, different invoices and separate human approval.
  A prior run had one teardown error after two settings overrides in a
  test. Corrected fixture restoration and reran the full gate.
- `npm.cmd --prefix web run build` passed. Edge passed eight PostgreSQL
  workflows, two synthetic browser tests and 15 response ownership tests.
  The local provider workflow held an in-memory HTTP reply through reload,
  submitted a proposal through the real gateway, approved as a reviewer,
  reloaded and matched the sole refund to the receipt and audit actor.
  The full browser gate passed again after separating the proposal and
  invoice labels. An additional synthetic local run captured the ignored
  previews `web/preview/provider-case.png` and `web/preview/provider-mobile.png`.
- Separate checks compared seven server serialization schemas with the
  TypeScript types and caught a deliberately narrowed field in memory.
  The final built UI had no page errors or horizontal overflow across
  eight widths from 320 to 1440 px with synthetic provider states.
  Existing Starlette and Lucide warnings remain.

### Review boundary

No live hosted or local inference, paid requests, hosted Actions or live
OIDC verification. No training, held-out cases, external publishing or
persistent demo migration. See [the upgrade steps](../README.md#investigation-providers).
The owner reviews the combined working tree before Feature 8. Suggested
commit boundaries are the earlier hygiene and L2 work, then the complete
Feature 7 runtime, migration, tests, console and documentation together.
No staging, commits or pushes.

## 2026-12-20 — Feature 8, evaluation catalog and glass console

The user authorized Feature 8 and supplied two design references. The
working tree began clean at `10826af`. The console still opens to Cases.
Frosted panels, violet glass artwork, warm accents and status text extend
through the investigation, review, Activity and Evaluations views. The
illustration is bundled locally. The screens use live API data and the
catalog uses historical evidence.

### Evidence and behavior

- `scripts/diagnose_qlora.py` verifies the saved comparison, configuration,
  adapter hash, tokenizer and v1.1 exports. Raw Windows export digests
  differ due to CRLF. Their in-memory LF digests match. The pilot's
  original byte checks and all source artifacts are unchanged.
- The owner-local run matched all 11 pinned artifact hashes. Its projection
  matched `data/evaluations/qlora-v1.1.json`. The tracked derivative is
  sufficient for the console without access to `pilot-runs`. A fresh
  checkout can audit the exports and reports missing source artifacts.
- The authenticated history permission gates `GET /api/v1/evaluations`.
  All three human roles can view the same sanitized synthetic data.
  The route accepts no file selectors. The loader validates the three
  allowlisted digests before parsing and omits unverified measurements.
- The matched explorer shows all 20 pairs, five regressions and 15 gains.
  Both arms scored 50% balanced. The adapter missed every eligible case.
  Development results are separate. The historical hosted report has
  no verified source file. See [the full analysis](evaluation.md).

### Reproduction and self-review

- Run `./scripts/dev.ps1 verify` and `./scripts/dev.ps1 browser` from a
  configured checkout. This pass used the scripts' local Docker database
  helper and the same Python gates in temporary source copies without the
  project .env or reserved definitions. Used the checkout's web build,
  Playwright specs and installed dependencies. Docker Desktop was stopped
  initially and was started for these checks.
- 252 backend tests passed in 177.68 s with zero skips. Plain and mock
  scenarios passed 3/3 each. Tests cover changed, missing, oversized and
  redirected files, negative grading, pair identity, access and revocation.
  Six original synthetic probe variants checked the payment target with
  the backend policy. A focused test found an oversized report classified
  as missing. The loader now reports failed verification and the gate passed.
- The [offline commands](evaluation.md#reproduce-the-checks-offline)
  verified 45 turns, 1,171 supervised tokens and a maximum input of 912
  tokens. Neither model inference nor training was required. No benchmark
  modules or held-out examples were used.
- `npm.cmd --prefix web run build` passed. Edge passed 11 browser tests
  plus 15 response-timing checks, including overlapping submissions, lost
  responses, a single matching receipt after reload, and paired navigation.
  The evaluation view fit ten widths between 320 and 1440 px. Reviewed the
  synthetic previews, increased contrast behind the verification label and
  aligned the mobile queue totals. Reran all   26 checks successfully.

## 2026-12-20 — VS Code Copilot evaluation focus correction

- Fixed paired-case keyboard focus in `web/evaluations.tsx`. Before Next or
  Previous becomes disabled at a boundary, focus moves to the paired-case
  selector. Middle navigation retains focus on the active direction button.
- Strengthened `web/console.spec.js` to verify middle navigation, advancement
  to the final regression, visible selector focus, reload and Back restoration.
- Verification: `npm run build` passed with TypeScript and Vite. The isolated
  evaluation scenario passed 4/4, and the complete Feature 8 browser gate
  passed 26/26 checks (eight workflows, three evaluation/provider tests and
  15 response-timing checks). Existing Lucide and Starlette warnings remain.
- No backend, provider, catalog, scoring or database behavior changed. No
  staging, commits, live inference or Feature 9 work.
  Existing Lucide build and Starlette test warnings remain.
- The local database was disposable. No persistent migrations, paid
  investigation calls, hosted Linux, live OIDC or external publication.
  Suggested review units are the evidence and backend checks, then the
  console, browser coverage and documentation. No Git writes or Feature 9.

### 2026-12-21 — Feature 9, operational evidence and isolated recovery

- Added a common disposable PostgreSQL runner for Windows and Linux CI.
  The earlier Compose path failed on a Windows-reserved port. The runner
  uses a generated credential, non-superuser database owner, loopback
  port assignment and temporary storage. Backend and browser verification
  no longer use the demo volume. Application settings honor the test
  runner's dotenv disable flag. The credential audit uses synthetic input.
- Added Ruff 0.14.10 to test dependencies, isolated the three offline
  utility tests from tokenizer imports, and added an optional manual job.
  Routine verification still uses nine explicit safe modules. It fails
  on lint errors, skips, deselection or incomplete collection.
- Added bounded JSON logs, SQL metrics and event summaries. The database
  query compares the historical receipt with the refund and proposal.
  The regression changes the current payment, then separately corrupts
  and removes the refund inside a rolled-back test transaction. Only the
  latter two changes trigger the ledger alert.
- Docker builds frontend assets separately, installs runtime wheels and
  runs as 10001:10001 with a read-only filesystem in the drill. A second
  verification confirmed the default shared configuration refuses startup.
  Packaged checks fetched the built UI and three verified evaluation
  reports. The hosted result remained unavailable.
- Final PowerShell gates with Python 3.13.5, Node 22.19.0 and local Docker
  passed. `verify` ran Ruff, 261 tests with no skips, three plain and three
  mock scenarios. `browser` passed TypeScript, Vite and 26 Edge checks.
  The existing Starlette HTTPX deprecation and Lucide bundler warnings
  remain. The optional three utilities passed offline, the read-only
  QLoRA diagnostic verified the archive, and `pip check` passed.
- `recovery` observed the post-commit exit, one natural lease reclaim,
  one original pending proposal and zero pre-review refunds. Same-key
  replay returned the same CAD 29 receipt. A new key returned 409.
  Readiness fell to 503 while liveness stayed 200. A clean restore
  returned readiness 200 and preserved exactly one proposal, one refund,
  one reviewer decision and one replay record. No ledger mismatch.
- Local checks covered workflow YAML, permissions, action pins, command
  parity, PowerShell and Bash syntax. A hosted Linux run is still required
  after owner publication. No external inference or deployment. Review
  all new and modified files together before any further feature work.

### Feature 10 local handoff (2026-12-21)

The final planned milestone is complete for a local simulation. The owner
requested one further project scan after the initial handoff. This entry
supersedes earlier test counts and the old instruction to start Feature 10.

#### Demo and handoff

- The [fresh-start commands](../README.md#operator-console) use constrained
  Python dependencies and the web lockfile. `./scripts/dev.ps1 demo` reserves
  a loopback port, applies migrations to disposable PostgreSQL, seeds the
  four payments and starts the API and independent mock worker. The
  [tour](demo.md) and screenshots show what the analyst and reviewer see.
  [Owner setup](owner-setup.md) covers configuration, cost, verification and
  disable steps for optional services. No new keys are needed.
- The [architecture](architecture.md), [API](api.md) and [experiment
  reference](experiments.md) keep transaction boundaries and longer
  procedures available without making them part of startup. The
  [evaluation report](evaluation.md) distinguishes a policy refusal from
  model success. The adapter missed all five eligible pairs despite 15/20
  total passes. Neither model exceeded 50% balanced accuracy on this set.
- A fresh Windows source copy excluded local settings, private artifacts
  and reserved examples. Python 3.13.5, Node 22.19.0, a new virtual
  environment, constrained editable install, `pip check`, `npm.cmd --prefix web ci`,
  the web build and `./scripts/dev.ps1 demo-check` all passed. The interactive
  launcher served the console on 8000. A second launch refused the busy
  port. Ctrl+C removed the temporary container and freed the port. The
  saved demo remained stopped.
- The rehearsal also passed with conflicting inherited database, identity
  and model settings. A wrong-server fixture received one configuration
  read and zero writes. The browser used separate role contexts and checked
  zero refunds at confirmation, the winning reviewer and proposal, one
  matching CAD 29 receipt after reload and history, no extra proposal or
  refund for the second case, and five archived regressions. The scripted
  model inspects all four payments, so run the separate-invoice example
  after the approval. The browser suite also checks that pair alone.
- Ran both [direct API example](api.md#simulated-refund-workflow) blocks
  and the [ledger check](demo.md#prove-the-ledger-count) in PowerShell on
  another disposable launcher port. A legacy approval and its v1 replay
  produced one CAD 29 row matching the payment, proposal and receipt IDs.

#### Project review and corrections

- Reproduced one latency sample for two resolved cases after rejecting
  a shared stale proposal. [Operator SQL](../scripts/operations.py) now uses
  the same primary or blocking proposal link as the queue. The new
  [PostgreSQL regression](../tests/test_integration.py) verifies two samples
  on rejection and zero on invalidation, with no refund in either case.
- A fake remote Docker context previously reached the engine command.
  [The launcher](../scripts/dev.ps1) now rejects overrides and nonlocal
  endpoints before that call, then pins the inspected context for info,
  volume, Compose and health commands. The [PowerShell fixture](../tests/test_dev.ps1)
  passed on Windows PowerShell and PowerShell Core. It uses no real engine.
- Pyright 1.1.407 initially reported 44 diagnostics across 45 selected files
  using the Windows app interpreter. After corrections, 43 app, script and
  test files passed with `.venv`, the container-only probe passed targeting
  Linux, and the audit passed using `.venv-qlora` for its optional tokenizer.
  The corrections make mandatory SQL results explicit, validate report
  dictionaries through Pydantic, narrow provider metadata, and assert
  required fixtures and a fresh lease. No checker or training dependency
  was added to the app. The historical test diagnostics are resolved for
  this selection. This was a scoped check, excluding benchmark definitions.

#### Verification after the scan

- `./scripts/dev.ps1 verify` passed the launcher fixture, Ruff, 263 tests
  with no skips, 3/3 plain scenarios and 3/3 scripted scenarios.
  `./scripts/dev.ps1 browser` passed TypeScript, Vite and 26 Edge tests,
  including concurrent submissions, response loss and access changes.
  The existing Starlette HTTPX deprecation and Lucide directive warnings
  remain. The [CI job](../.github/workflows/backend.yml) includes the
  context fixture and the independent four-part rehearsal.
- Checked local links and anchors in 12 Markdown files, parsed 17 PowerShell
  and five Bash examples, and compared the owner checklist to the settings
  template. Workflow YAML, pinned actions, permissions and CI command parity
  were checked locally. The hosted run still requires owner publication.
- `./scripts/dev.ps1 recovery` rebuilt the non-root image. The crash after
  commit preserved one pending proposal and zero refunds. A retry returned
  the same receipt. A different key conflicted. During the outage readiness
  was 503 and liveness was 200. A clean restore returned readiness 200
  with one proposal, one refund, one approval event and one replay record.
  There was one worker retry, one approval conflict and zero ledger errors.
- The three offline utility checks passed. `python -B -m scripts.diagnose_qlora`
  verified the frozen archive. The separate offline `--tokens` check verified
  45 turns with a longest input of 912 tokens. No weights, datasets, reports
  or migration files were edited. No training or reserved evaluation ran.
- Stop for owner review. Follow the [resume checkpoint](#resume-checkpoint-2026-12-22-post-handoff-review)
  for the launch command, outstanding limits and suggested review boundaries.

### Post-handoff review (2026-12-22)

This pass verified and refined the ten planned features in the owner's
working tree. No migration, model training, deployment or Git write was needed.

#### Findings and fixes

- **Approval.** Before correction, a Boolean version could approve version 1.
  A legacy pending proposal could also refund the other member of a pair
  after a timestamp correction reversed the capture order. Both returned 200.
  The [API](../ops_agent/main.py) now requires a positive JSON integer, and
  [policy v3](../ops_agent/policy.py) checks refunds on both captures.
  The regressions now return 422 and 409 respectively. The original approval
  key still replays the exact receipt. The payment fingerprint format stays
  at v2 so unchanged proposals continue to work.
- **Concurrent writes.** The [PostgreSQL tests](../tests/test_integration.py)
  synchronize two approvals on different invoices after both miss the same
  replay key. One commits, the other conflicts and stays pending. One refund,
  one approval event and one replay record remain. A separate test verifies
  competing reviewer identities and the winning actor and target.
- **Worker.** The [gateway](../ops_agent/gateway.py) rejects duplicate JSON
  fields. The [worker](../ops_agent/worker.py) checks the listed facts again
  under lock. A negative answer conflicting with a clear pair and a proposal
  choosing between two pairs require clarification. Neither path creates
  a refund or needs another model call. See [examples](architecture.md#how-the-worker-checks-a-model-answer).
- **Isolation.** The demo and verification launchers clear inherited database
  routing. Persistent startup rejects conflicting credentials. The doctor
  checks remote probe permission and handles malformed local model replies.
  The [launcher tests](../tests/test_dev.ps1) passed on both Windows shells.
  Saved volumes were excluded from this run.
- **Console.** [Display helpers](../web/display.tsx) and [review controls](../web/review.tsx)
  are separate from route and session handling. The analyst can edit a sample
  request, search short references and inspect timed steps. Approval requires
  a visible comparison with another capture on the target invoice. An evidence
  change closes confirmation. An early browser run exposed a historical
  response fixture with no payment ID. The receipt now omits that optional
  label when absent. The normal rehearsal checks the full stored payment ID.

#### Local verification

| Check | Observed result |
| --- | --- |
| `./scripts/dev.ps1 verify` | PowerShell fixture, Ruff, 293 passed in 173.42 s, zero skips, 3/3 plain and 3/3 scripted scenarios. |
| `./scripts/dev.ps1 browser` | TypeScript and Vite passed. 26/26 Playwright checks passed, including 15 response timing checks also run independently. The last formatting pass rebuilt all 11 output files byte for byte. |
| `./scripts/dev.ps1 demo-check` and `python -B -m scripts.demo --check --capture` | Both passed all four checks despite deliberately conflicting inherited settings. Checked horizontal fit on the review screen from 320 to 1440 px. Reviewed seven synthetic [screenshots](demo.md) from one session. |
| Temporary clean install | Copied only the app, migrations, demo and build inputs, public reports and setup fixtures. A fresh venv, constrained editable install, `pip check`, `npm.cmd --prefix web ci`, build and four-part Edge demo passed. No project secrets or existing databases were copied. |
| `./scripts/dev.ps1 recovery` | Rebuilt non-root image. Worker crash, lost response, outage and fresh restore passed. [Latest measurements](operations.md#local-repeat-on-2026-12-22) include one retry, one conflict and zero ledger inconsistencies. |
| Pyright 1.1.407 | Zero errors or warnings across 43 selected application, script and test files, one Linux probe and the diagnostic using the optional training environment. |
| Offline evidence | Three selected training utility tests passed. The diagnostic verified the archive. The cached tokenizer verified 45 turns with a maximum of 912 tokens. No new model scores. |
| Documentation and CI | 214 local references across 12 Markdown files resolved. Two PowerShell scripts, 17 PowerShell examples and five Bash examples parsed. Five synthetic configuration cases passed in Git Bash. Workflow YAML, pinned actions, read permissions and the manual training option were checked locally. |

The temporary demo stopped, the local demo port was released and no
containers from the test images were running at handoff.

Starlette still warns about its HTTPX test client, and Vite reports ignored
Lucide module directives. These did not fail the checks. The local results
do not establish hosted CI, shared identity, provider compatibility or
production readiness. Stop for owner review at the [current checkpoint](#resume-checkpoint-2026-12-22-post-handoff-review).

### Production readiness review (2026-12-22)

Historical baseline before [production hardening](#production-hardening-2026-12-22).

**Local simulation verified. Hold staging and production sign-off.**
Checks used the current working tree, including the untracked packaging,
console and operational files. No deployment was attempted.

- Repeated `./scripts/dev.ps1 verify` with 293 passes in 199.04 s, zero
  skips, the launcher fixture, Ruff and both 3/3 scenario runs. Repeated
  `browser` with TypeScript, Vite and 26/26 Playwright passes, `demo-check`
  with 4/4 checks and `recovery` with 4/4 drills. The recovery run counted
  one retry, one approval conflict and zero ledger inconsistencies.
- Local image `4a95793661c5` ran as UID/GID 10001. All 11 web assets
  matched the local build. All 36 installed distributions other than pip
  matched the backend pins. Package consistency checks passed. This
  comparison establishes what was installed, without a security advisory scan.
- Without shared identity settings the API and worker refused startup.
  With a migrated disposable database the default image reported ready
  yet rejected a simulated HTTP upstream login with 403. After trusting
  the isolated proxy, a candidate non-owner role still received 503 on
  callback. Lock attempts on five readable tables returned SQLSTATE 42501.
  See the [runbook](operations.md#production-check-on-2026-12-22).
- A temporary role with guarded lock permissions passed the signed fixture
  flow. Requests with a demo persona, an unrelated origin or missing CSRF
  were denied. An unrelated workspace received 404 for the case and
  proposal. Readiness was 200 even while the worker was absent. Starting
  the separate worker produced the proposal. Analyst approval returned 403,
  reviewer approval and replay both returned 200. One refund, one decision
  and one replay record persisted. No external model calls ran.
- Additional Edge checks used the built UI on loopback HTTPS directly and
  through a temporary TLS proxy. Two separate identities signed in and
  signed out. The receipt, audit and ledger agreed after reload. The tests
  used a synthetic issuer and test-only certificate acceptance. They do
  not cover the owner's real identity service or production network.
- Windows logged socket resets during TLS connection cleanup with the
  default Proactor loop. The proxy run had no HTTP 5xx or page errors.
  A repeat using a Selector loop in the temporary harness passed with no
  resets or tracebacks. The shipped server configuration is unchanged.
  The existing Starlette and Lucide warnings remain.
- Next safe action is owner review of the [release evidence still needed](operations.md#release-evidence-still-needed).
  No release, application, migration or infrastructure change was made.

### Production hardening (2026-12-22)

**Three findings addressed locally. Hold shared release.** Review the
[runbook](operations.md#production-hardening-on-2026-12-22) and the full
working tree at `6992ca4`, including untracked files. The package and
browser used synthetic identities, temporary PostgreSQL and mock inference.
No migrations or grants were applied to a saved or remote database.

| Finding | Change and observed result |
| --- | --- |
| HTTPS login failed at an HTTP upstream | `TRUSTED_PROXY_IPS` is empty by default and shared-only. The API preserves the socket peer and checks the registered Host. A trusted peer with one replaced HTTPS scheme could sign in. Wrong Host, untrusted peer, competing scheme headers and a foreign Origin were denied. |
| A read-only account could not lock sign-in and payment rows | `0008_runtime_health` adds guarded lock columns and a pending-insert restriction. `scripts.runtime_grants` prints separate API and worker SQL. Missing lock, excess membership edit and schema creation privileges each caused readiness 503. Non-owner roles completed review and replay without source-data writes. |
| The API reported ready without a worker | Polls and reservations update a transient progress row. Shared readiness, `/health/worker` and the operator monitor detect missing or stale progress. Integration tests also covered old queued work, expired leases and recovery. Local readiness still permits an API without a worker. |

#### Reproduction and evidence

From an initialized checkout with local Docker and `CI=true`, use the
[Windows or Linux commands](operations.md#run-the-gates). The following
measurements are from Windows with Linux containers.

- `./scripts/dev.ps1 verify` passed the launcher fixtures, Ruff, **309 tests**
  in 173.26 s with zero skips, then 3/3 plain and 3/3 mock scenarios.
  The 0008 to 0007 to 0008 round trip preserved the ledger and replay
  receipt and discarded old polls. A direct lock-column edit returned 42501.
- `./scripts/dev.ps1 browser` passed TypeScript, Vite and 26/26 Playwright
  tests. `./scripts/dev.ps1 demo-check` passed 4/4 with a fresh database,
  separate roles, one refund after reload and no second proposal for
  equal amounts on separate invoices.
- `./scripts/dev.ps1 recovery` rebuilt the non-root image and passed the
  four local drills and two shared checks. The [results](operations.md#local-hardening-results)
  include one retry, one conflict and zero ledger discrepancies. The shared
  probe uses pre-verified sessions. It checks progress, evidence, allowed
  actions, reviewer and proposal IDs, one receipt on reload and same-key
  replay. A stopped worker's poll was aged in the disposable database.
  The final repeat also verified that a worker using the API account
  failed before claiming a run or recording progress.
- Final local image `dd9ffe4af696` passed `pip check`. The 36 distributions
  besides pip matched the constraints. All 11 console assets matched the
  checkout byte for byte. The 51 application files stayed inside the
  package allowlist. No application or test PostgreSQL containers were
  running after cleanup. This is a consistency check only.
- Additional one-off Edge runs used signed OIDC fixtures with cross-site
  `form_post` and a temporary test certificate, directly and through
  a loopback TLS proxy. Both desktop analyst and 390 px reviewer signed
  in and out. The proxy returned two 303 callbacks, two 204 logouts
  and no 5xx responses. The reviewer and proposal matched the audit.
  A reloaded CAD 29 receipt matched the one refund, with zero remaining
  sessions, page errors or external inference calls.

#### Self-review and limits

- The first proxy browser attempts timed out after successful responses.
  The temporary harness then avoided repeated trust-store setup on its
  private HTTP hop and allowed longer UI waits. Two proxy runs passed.
  No timeout or certificate handling in the application changed. Windows
  logged four socket resets during direct TLS cleanup with the Proactor
  loop. Repeating with a Selector loop passed without resets.
- Self-review added rejection of schema creation and elevated role
  attributes, a completed-run check before approval and explicit worker
  checks during database loss and restore. The first Linux type check
  exposed a possibly unbound result in the shared probe. The probe now
  waits for a terminal run and fails explicitly on timeout.
- Offline Pyright 1.1.407 passed on 48 application, script and test files,
  two probes under the Linux target and the separate QLoRA diagnostic.
  The grant CLI matched the SQL applied by the drill and rejected four
  invalid role arguments. All 12 Markdown files passed local link checks.
  The workflow parsed with pinned actions and read-only repository access.
  Both PowerShell scripts, 17 PowerShell blocks and seven Bash blocks
  passed syntax checks. The working diff passed whitespace checks.
- The existing Starlette TestClient deprecation and Lucide bundler
  warnings remain. The grant check covers the mapped objects and role
  flags. The owner still needs to audit memberships, default grants,
  ownership and actual connection paths. Readiness is a routing signal.
  A monitoring command alone cannot deliver an external notification.
- **Next safe action** is owner review. Require separate authorization
  for staging. Verify real TLS and OIDC, service permissions, alert
  delivery, hosted CI, security and load checks, and a separate restore
  before release. No staging, commits, pushes or deployment occurred.
