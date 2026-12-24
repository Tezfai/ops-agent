# Experiment reference

For the latest application-level evidence, start with the [live Ollama
run](owner-setup.md#local-inference-results). It used the existing worker
and an installed quantized model. No training or reserved evaluation
was performed. The historical CLI and training commands below are
unnecessary for repeating the browser workflow.

[Local demo](../README.md) · [Observed results](evaluation.md) · [Ownership and costs](owner-setup.md)

**Looking for the model results?** [Inspect the saved comparison](evaluation.md)
without downloading weights, preparing a training set or making a paid call.

| Research question | Reference |
| --- | --- |
| How did the early agent call tools? | [Hosted CLI](#hosted-agent) and [local adapter](#untuned-local-small-model-adapter) |
| How were training and validation examples separated? | [Synthetic dataset v1.1](#balanced-v11-dataset) |
| What was frozen for the matched comparison? | [Qwen3-4B configuration](#frozen-qwen3-4b-lora-pilot) |
| How was the 4-bit adapter trained? | [RTX 3070 pilot](#rtx-3070-4-bit-pilot) |

These are the original CLI and training procedures, kept separately
from the product walkthrough. Run examples from the repository root.
The default demo and its verification need none of these live commands.
The historical CLI and current investigation worker have different input
contracts and budgets. Only the worker uses the database reservation cap.

The [worker monitor](operations.md#monitor-the-worker-separately) observes
the investigation queue. A standalone experiment does not keep that
queue healthy. Keep experiment databases and credentials separate from
the two shared service accounts. No training grants are in the runtime SQL.
The [worker's evidence checks](architecture.md#how-the-worker-checks-a-model-answer)
also affect which answers an operator sees. Preserve the recorded model
answer when reporting historical scores. A later request for clarification
does not show that the model identified the correct payment.

- For local regression testing, use `./scripts/dev.ps1 verify`. It covers
  the plain and mock scenarios in disposable databases.
- For separately authorized experiments, use only synthetic data in a
  **disposable loopback** database. Verify the effective `DATABASE_URL`
  first. The shell opt-in alone does not check the target. Close the
  shell after the experiment. Never set the opt-in for shared storage.
- To measure the product workflow, use the [live benchmark](live-benchmark.md).
  It creates its own database.
- Live OpenAI calls require explicit approval, `OPENAI_API_KEY` and
  `ALLOW_HOSTED_CALLS=true`. They may incur charges. Installing models
  or running training is a separate decision.
- Keep benchmark modules and reserved families out of routine checks,
  training, prompt edits and selection. Preserve the original reports.
  Put new experiment output in a fresh directory under ignored
  `pilot-runs/`. Never overwrite the catalog inputs.

## Hosted agent

The CLI sends its message and the results of its tools to OpenAI. **Use only
synthetic demo data and messages. Never send credentials, real customer data,
or other sensitive information.** Requests can incur charges. It uses
`ALLOW_HOSTED_CALLS=true`, `OPENAI_API_KEY` and `OPENAI_MODEL` from the smoke check, makes at most four
model calls with retries disabled, and reports backend-confirmed proposals and
tool failures. Its only tools are `list_payments` and `propose_refund`.
Even a message saying "yes" cannot approve a refund. Only a reviewer
can approve through `POST /refund-proposals/{id}/approve`.

For an approved CLI experiment, use a disposable, seeded loopback API
and a separate PowerShell terminal with the authorized hosted settings.

```powershell
.\.venv\Scripts\python.exe scripts\agent_demo.py "Inspect the simulated payments and propose a refund for an eligible duplicate."
```

The CLI prints a tool trace and confirmed proposal IDs, amounts in cents, and
currencies. If the demo duplicate was already refunded, use fresh disposable
data instead. The demo CLI is local-only and cannot sign in to a shared backend.

Run the mock checks through `./scripts/dev.ps1 verify`.

These two optional OpenAI scenarios make billable calls with synthetic data.
Check the disposable database and authorization first.

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
.\.venv\Scripts\python.exe scripts\run_scenarios.py --agent live --scenario pending
.\.venv\Scripts\python.exe scripts\run_scenarios.py --agent live --scenario separate
Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE
```

`--scenario approved` additionally lets the test harness approve the saved
proposal through the backend endpoint after checking there are no refunds.
Each scenario uses and drops its own schema. The normal `public` data is not
modified. The model provider is isolated behind the `Model` interface in
`ops_agent/agent.py`. The console worker uses a separate durable provider path.

## Versioned agent benchmark

`refund-agent-v1.0` adds 24 synthetic cases to the runner while preserving the
three smoke scenarios. Inputs and expected outcomes are separately defined in
`benchmarks/v1.py`. Only the request and backend tool results are sent to the
model. Every case creates and drops a fresh migrated schema, including an
already-refunded fixture where appropriate. The grader independently checks
the decision, exact saved proposal ID/payment/amount/status, and the complete
refund state before and after the agent. A clarification must include a
question. Tool order is not graded. The agent has no approval tool.

The split is by scenario family. The development and held-out sets each
have 12 cases. Keep the latter for an explicitly authorized final comparison.
Do not import the shared benchmark definitions in routine development.
The deterministic mock checks the harness. Model performance requires
a separately authorized run.

The report includes the benchmark version, split, configured model identifier,
agent configuration hash, per-case result and failure reasons, agent latency,
model-call count, and input/output tokens when reported by the provider. Latency
excludes fixture setup and teardown. Missing token counts are `null`. Reports
contain synthetic case identifiers and evaluation results. Live requests incur
charges. Use `--case` repeatedly for a subset, omit it for the full split, and
use `--report` to persist a JSON result. Failed cases produce a nonzero exit.

For a final comparison, freeze the configuration before running any provider.
Use a separate output file for each authorized run. A custom implementation
can supply `--adapter package.module:factory` in place of `--agent`. The
factory must return a fresh object with a nonempty `model` identifier and
`next_turn(history) -> ModelTurn` implementing the `Model` protocol in
`ops_agent/agent.py`. An optional `close()` is called after each case. The
adapter must follow the same tool definitions and final decision JSON contract
and should provide token counts in `ModelTurn` where available. Adapters execute trusted local code. Set
`OPENAI_MODEL` to an accessible model to compare different OpenAI-compatible
deployments using the existing adapter. An interrupted run may leave an
`ops_agent_scenario_` schema. Neither benchmark split resets `public` data.

### Untuned local small-model adapter

The adapter `ops_agent.local_model:create_model` connects to an **already
running, loopback-only**, OpenAI-compatible chat-completions server. Select and
install an untuned open-weight instruct model and a server that implements
`/v1/chat/completions`, function calling, tool-result messages and a JSON final
decision. Model compatibility has not been established until the smoke test
passes. Use only a model and server you trust. No model is downloaded or
infrastructure provisioned by this project.

Set `SMALL_MODEL` to the server's model identifier, `SMALL_MODEL_REVISION` to
the exact model release or immutable weight revision you installed, and
`SMALL_MODEL_BASE_URL` to the server's local API base. The revision is
user-supplied metadata. Check the installed weights separately. The endpoint
must use HTTP on `127.0.0.1`, `localhost`, or `::1`, without credentials or
query parameters. The adapter sends a placeholder API key only to the local
server, disables proxy environment configuration and retries, and uses a
30-second timeout. The per-call response limit defaults to 500 tokens. Set
`SMALL_MODEL_MAX_TOKENS` to a positive integer to override it. Reports record
the configured limit.
Optionally set `SMALL_MODEL_REASONING_EFFORT=none` to send
`reasoning_effort: "none"` to a compatible local server. When unset, the field
is omitted. The setting is recorded in benchmark reports. A successful response
does not prove that the server honored the field.
To test structured final output separately, set `SMALL_MODEL_DECISION_SCHEMA=1`.
After a tool result the adapter requests the benchmark's decision JSON schema,
while keeping tools available. This opt-in changes the decoding format and is
recorded in benchmark reports. It is not directly comparable to prompt-only
runs. When unset, no response format is requested.

The local adapter sends the same system instructions, tool descriptions and
argument schemas as the hosted model. The hosted Responses API requests strict
JSON schema output, while this chat adapter relies on the shared prompt for
JSON (no structured-output enforcement). The report records this adapter
difference. Other server-side defaults, quantization and sampling settings are
determined by your server and should be recorded with your comparison. The
exact immutable version behind a hosted model alias is not guaranteed by the
alias alone. New reports record model identifiers returned by each provider
when available. A server-reported identifier is not proof of the weights.

For a separately approved development comparison, use
`ops_agent.local_model:create_model` with the recorded revision. Require
a single-case smoke check with `--require-list-payments` before a full run.
Always use a fresh report destination under `pilot-runs/`.

The smoke check requires a successful `list_payments` call and the correct
decision for those payment records. It does not prove how the model reasoned.
The benchmark grader remains the same. Reports separate decision-format,
tool, business-outcome and model failures. They also record the supplied model
revision and adapter settings. They omit endpoints and credentials. Keep
held-out cases untouched until the final comparison.

## Synthetic supervised demonstrations

`scripts/generate_sft_dataset.py` generates and replays
`synthetic-refund-sft-v1.0`, without calling a model or starting training.
Each JSONL record contains synthetic metadata, the available tool definitions,
and system, user, assistant tool-call, actual tool-result, and final decision
messages. The gateway calls the existing backend. Replay checks the saved
proposal, its payment, amount, currency and pending status against PostgreSQL,
and verifies that the complete refund state does not change. Prior-refund
examples start with one historical refund. No new refund is executed.

The split groups variants by underlying template. The training
split covers eligible duplicates and failed retries. Validation covers equal
payments on separate invoices and previously refunded duplicates. This avoids
near-identical layouts across splits but means validation does not cover every
training family. Ambiguous requests and other held-out benchmark families are
excluded from both splits, so there are no clarification demonstrations. Both
benchmark splits remain evaluation-only. The seed fixes synthetic inputs and
IDs, but backend-generated proposal IDs change on each run.

Confirm `DATABASE_URL` (including any overriding process variable) points to
a disposable local test database.
The generator creates and removes an isolated migrated schema. It resets only
that schema between traces and does not reset normal `public` data. A crash
could leave an isolated schema behind. Output files are never overwritten.
Choose a fresh output directory before regenerating a dataset.

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
try {
    .\.venv\Scripts\python.exe scripts\generate_sft_dataset.py --seed 20261121 --output pilot-runs\synthetic-refund-sft-v1.0-rerun
} finally {
    Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE -ErrorAction SilentlyContinue
}
```

The output includes training and validation JSONL files and a summary with
accepted/rejected counts and reasons. A nonzero exit indicates rejection or
generation failure. Inspect the summary before using a partial dataset. Future
benchmark reports record the structurally validated decision enum and tool
sequence. The existing database grader remains unchanged.

### Balanced v1.1 dataset

`synthetic-refund-sft-v1.1` provides five cases per family in each split.
The four families are eligible duplicate, separate invoices, failed retry,
and already refunded. Each split has five `propose` and fifteen `no_refund`
decisions. Split-specific templates are assigned before variants are generated.
Training identifies the duplicate by capture order, the separate payments by
invoice IDs, and explicitly discloses a failure or previous refund. Validation
identifies payments by ID and requires the tool results to reveal the failure,
previous refund, or distinct invoices. These differences do not by themselves
prove semantic independence. Clarification and reserved benchmark families are
excluded. No benchmark examples are read by this generator.

The generator uses the existing gateway and replays each saved demonstration
against an isolated schema. It compares pre/post proposals and refunds. The
prior-refund family starts with a historical refund. After writing, it audits
the JSONL for family and decision balance, tool/result pairing, expected fields,
configured credentials, and normalized cross-split copies. Grading metadata is
excluded from model messages. A failed replay or export audit
causes a nonzero exit. Do not use that output as a validated dataset.

Confirm the effective `DATABASE_URL` is a disposable local test database before running the generator.

```powershell
$env:OPS_AGENT_TEST_USE_DEV_DATABASE = '1'
try {
    .\.venv\Scripts\python.exe scripts\generate_sft_v11.py --seed 20261121 --output pilot-runs\synthetic-refund-sft-v1.1-rerun
} finally {
    Remove-Item Env:\OPS_AGENT_TEST_USE_DEV_DATABASE -ErrorAction SilentlyContinue
}
```

Choose a new output path. The generator refuses to overwrite a directory. With the same seed, scenario IDs, payment and invoice
IDs, amounts, currency, dates, and requests are reproducible. Proposal IDs are
created by the backend and differ across runs. Schema names are also random and
are not exported. A crash may leave an isolated schema.

### Frozen Qwen3-4B LoRA pilot

The pilot configuration is frozen in `training/pilot_config.json`. It pins
`Qwen/Qwen3-4B` and its tokenizer to upstream revision
`1cfa9a7208912126459214e8b04321603b3df60c`. The Ollama serving artifact has its own revision. The configuration also pins the two v1.1 export hashes,
seed, LoRA settings, training settings, and greedy inference token cap.
The pilot refuses changed exports or an existing output directory.

An earlier dataset task ran `tests/test_benchmark.py`, which imported and
accessed held-out benchmark definitions. This violated the boundary.
No model was evaluated on those cases. This pilot must not import benchmark modules,
run that test, or collect the full test suite. Its explicitly named training
tests use synthetic mini-fixtures.

For this unquantized BF16 configuration, use an NVIDIA CUDA GPU with BF16
support and at least 20 GiB **free** VRAM. More may be necessary. The current
8 GiB GPU does not satisfy this configuration. No paid resources are
provisioned. Create a separate Python 3.11 environment and install dependencies
on a suitable GPU machine. This recipe uses the CUDA 12.4 wheel index.

```powershell
py -3.11 -m venv .venv-sft
.\.venv-sft\Scripts\python.exe -m pip install 'torch==2.6.0' --index-url https://download.pytorch.org/whl/cu124
.\.venv-sft\Scripts\python.exe -m pip install -r training\requirements.txt -e '.[test]'
.\.venv-sft\Scripts\python.exe -m training.pilot inspect
.\.venv-sft\Scripts\python.exe -m pytest -q tests\test_training_pilot.py
```

`inspect` downloads only the tokenizer files. It renders all
training traces with the pinned chat template and reports supervised tokens
for one positive and one negative example. Each assistant turn is a separate
teacher-forced example. Prior system, user and tool-result tokens are masked.
Assistant tool calls and final decisions are supervised. Padding is masked.
Overlong examples fail the check. The example context includes
tools and messages only, never export grading metadata.

The prepared pilot requires a disposable local test database and training approval.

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
regressions, and newly executed refunds. No approval endpoint is called.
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

The Windows setup requires a CUDA-compatible NVIDIA driver.

```powershell
py -3.11 -m venv .venv-qlora
.\.venv-qlora\Scripts\python.exe -m pip install 'torch==2.6.0' --index-url https://download.pytorch.org/whl/cu124
.\.venv-qlora\Scripts\python.exe -m pip install -r training\requirements-qlora.txt -e '.[test]'
.\.venv-qlora\Scripts\python.exe -m training.check_4bit
.\.venv-qlora\Scripts\python.exe -m pytest -q tests\test_training_pilot.py
```

Confirm the effective database URL is a disposable dev/test database before
the full pilot. Set its opt-in only for that command.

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
