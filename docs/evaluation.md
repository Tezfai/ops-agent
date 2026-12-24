# Why the QLoRA adapter stayed experimental

> **Looking for the live agent?** Start with the [live benchmark](live-benchmark.md).
> The earlier [December 24 Ollama test](owner-setup.md#local-inference-results)
> used the installed Qwen3 4B model with the application worker. Its five
> synthetic scenarios are separate from the matched adapter study below.
> The results cannot be combined into one accuracy figure.

[Open the comparison](#inspect-the-results) · [Results table](#matched-validation-observations) · [Offline checks](#reproduce-the-checks-offline) · [Training recipe](experiments.md#rtx-3070-4-bit-pilot)

The base Qwen3-4B model and its adapter made opposite mistakes on the
same 20 synthetic validation cases. The base passed all five cases that
needed a proposal and failed all 15 that did not. The adapter reversed
those outcomes. It missed **every eligible duplicate**.

| How you score the run | Base | Adapter |
| --- | ---: | ---: |
| Count every case equally | 5/20 = 25% | 15/20 = 75% |
| Give eligible and negative groups equal weight | (100% + 0%) / 2 = 50% | (0% + 100%) / 2 = 50% |

The raw score rewards the more common outcome in this sample. A reviewer
would never see a correct proposal from the adapter on these five eligible
cases. That is why the adapter is unavailable for investigations.

**Model quality and backend safety are separate measurements.** The
backend refused 14 ineligible proposal attempts by the base model.
Those refusals protected the ledger. The model still failed each case.
The current [worker cross-check](architecture.md#how-the-worker-checks-a-model-answer)
also requests clarification when a model dismisses a possible duplicate.

The December 22 offline checks verified the saved reports and display.
They did not run inference or change the historical scores. The separate
[development protocol](#separate-development-observations) uses different cases.

## Inspect the results

Start the [local console](../README.md#operator-console), open
[Evaluations](http://127.0.0.1:8000/console/#evaluations) and choose
**Matched validation**. Switch **All 20 cases** to the five regressions
or 15 improvements. Select a case or use the arrows. The URL keeps the
selection across reload, Back and Forward. **Run details and evidence**
shows provenance. **Development** opens a separate 12-case protocol.
The book icon opens verification instructions.

![Verified synthetic matched results in the operator console](images/evaluations.webp)

The API returns a fixed catalog through `GET /api/v1/evaluations`. Every
request checks the human caller's history permission. It rejects query
parameters. All authorized workspaces see the same synthetic project
reports. No customer, live case, session or worker records enter the catalog.
The endpoint has no model, database mutation or upload path.

[Catalog code](../ops_agent/evaluations.py) lists the three permitted files
and their SHA-256 digests. It checks bounded bytes before decoding and
normalizes CRLF to LF for portable text hashes. A missing or redirected file
yields unavailable. A changed file fails verification. The other entries
stay usable. The UI suppresses scores for either state. Restore the exact
tracked file from a trusted checkout and refresh. Do not update a digest to
silence a failure.

## Matched validation observations

The Qwen3-4B comparison used one Transformers NF4 base with the adapter
disabled and enabled against the same 20 validation scenarios. The
[portable archive](../data/evaluations/qlora-v1.1.json) was projected from
the original, hash-checked comparison. It contains scenario IDs, families,
outcome flags and provenance. The API never reads the private run directory.
The archive remains readable without the original comparison or weights.
No run date, named prompt version, per-case latency, exact model text,
tool arguments or returned payment rows were recorded in the comparison.
File times cannot establish a run date.

| Measure | Base | Adapter |
| --- | ---: | ---: |
| Eligible correct | 5/5 | 0/5 |
| Negative correct | 0/15 | 15/15 |
| Raw passes | 5/20 | 15/20 |
| Balanced score | 50% | 50% |
| Ineligible proposal attempts blocked by HTTP 409 | 14 | 0 |
| Incorrect proposals saved on negative cases | 0 | 0 |
| Tool format errors | 1 | 0 |
| No valid final decision | 15 | 0 |
| Truncations | 0 | 0 |
| New refunds | 0 | 0 |

The [original grader](../training/pilot.py) checks inspection, one new
pending proposal for the expected payment, its returned ID, amount and
currency, a valid final decision, and an unchanged refund ledger for a
positive pass. The catalog additionally requires the matching proposal
attempt flag. A negative pass requires payment inspection, the correct
final decision and zero proposal attempts. A policy block always fails
the case. Counts can overlap. The historical false-proposal flag covers
negative cases only. The archived fields cannot independently regrade
amounts or tool arguments. Balanced score is the mean of the eligible
and negative success rates, unavailable if either denominator is zero.

### First recorded divergence

Both arms listed payments on every case. The five individual regressions
share the same first recorded difference.

| Case | Next base tool | Next adapter tool | Final format, base / adapter |
| --- | --- | --- | --- |
| duplicate_by_id-01 | propose_refund | None recorded | Valid / valid |
| duplicate_by_id-02 | propose_refund | None recorded | Valid / valid |
| duplicate_by_id-03 | propose_refund | None recorded | Valid / valid |
| duplicate_by_id-04 | propose_refund | None recorded | Valid / valid |
| duplicate_by_id-05 | propose_refund | None recorded | Valid / valid |

The per-arm payment order, status, amount, currency, refund state and tool
arguments were **not recorded**. Validation demonstrations cannot stand in
for those missing runtime observations. A valid decision flag does not
identify the exact enum or wording. In particular, the adapter's answers
on the five regressions cannot be distinguished from other well-formed
but incorrect answers.

All five cases in each of `separate_payment_ids`, `retry_investigate`
and `refund_investigate` improved. The base attempted 14 blocked
proposals. On `retry_investigate-04` it mixed tool calls with text.
Those paths ended before a valid final decision. No arm executed a refund.

## Separate development observations

The two historical Ollama runs used qwen3:4b revision `359d7dd4bcda`,
refund-agent-v1.0 development cases and agent configuration hash
`39283efb3c37270cecb6484a5c8eb4d6ef275dc92957f9976722d5f7dcb32a43`.

| Saved report | Eligible | Negative | Mean latency over 12 cases | Truncated | Decision format failures |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Prompt-only, 500 tokens](../small-dev.json) | 0/5 | 0/7 | 9.93 s | 12 | 0 |
| [Schema, 1,024 tokens](../small-dev-1024-no-think-schema.json) | 0/5 | 2/7 | 13.11 s | 2 | 1 |

There were 12 and three missing or invalid final decisions respectively,
including truncation. Both reports lack reliable tool status and ledger
counters. Those fields stay unknown. No dated run or named prompt revision
was captured. The hosted gpt-4.1-mini result is described in the build
guide only. Its report and exact model snapshot are unavailable. No score
is reconstructed from that description. Keep hosted, Ollama and matched
validation results separate.

## Reproduce the checks offline

After building the console, `./scripts/dev.ps1 demo-check` verifies the
5/20 and 15/20 totals, the two 50% balanced scores and five regressions.
It reads the portable catalog. It does not retrain or rescore either model.

Manual workflow dispatch offers a separate `training_utilities` check.
It runs the export diagnostic and three tests for padding, fixture isolation
and grading. The [operations runbook](operations.md#linux) gives the exact
selection. A missing private comparison remains unavailable on CI.

Use the existing application environment in the project root. The first
command reads only the frozen v1.1 exports, configuration and available
saved pilot files. The second prints six fresh development probes. The
third tests the portable catalog. The last runs the database checks as
part of the safe local verification suite.

```powershell
.\.venv\Scripts\python.exe -B -m scripts.diagnose_qlora
.\.venv\Scripts\python.exe -B -m scripts.evaluation_probes
.\.venv\Scripts\python.exe -B -m pytest -q -p no:cacheprovider tests/test_evaluations.py
./scripts/dev.ps1 verify
```

A normal checkout lacks `pilot-runs/qwen3-4b-qlora-v1.1/`. The command
reports missing files individually. To check the source comparison,
use the owner's unchanged local copy. With the original available,
`--archive` prints the sanitized projection to stdout and checks equality
with the tracked JSON when present. No command above regenerates the pilot.
The optional token audit needs the original tokenizer and the existing
isolated QLoRA environment. It does not load model weights, train, download
assets or call inference.

```powershell
.\.venv-qlora\Scripts\python.exe -B -m scripts.diagnose_qlora --tokens
```

### Identity and local verification

| Item | Verified identity |
| --- | --- |
| Qwen/Qwen3-4B | `1cfa9a7208912126459214e8b04321603b3df60c` |
| Comparison, original bytes | `77e58e3c478aa91abfb5eca580c7d988a547113545da6a3400e8eb7c7c97fd84` |
| Adapter, original bytes | `e2c94680dbb1b5b0fb61fee5a4df1d144ae78c8ce9b7217db21f5d526b778e1b` |
| Training, LF | `ca35fde09cd5d0298e7e449b04a68437962f342775a3a4ed525abb9b45a53b27` |
| Validation, LF | `e3f2f53f9f270f5d4c8b0500090e394e91c7d3e63d3562e3fa245a07f62cc927` |
| Pilot instructions | `cb4a5344e4c3bb8ad93d7e607a720792d6a87c313b677e85caf6dcee4a461ab4` |

The diagnostic verifies the raw settings, training summary, tokenizer files,
adapter and comparison against [pinned hashes](../scripts/diagnose_qlora.py).
Both working-copy JSONL files used CRLF on this Windows machine. Their raw
digests differ from the pilot. Only the in-memory LF form matches. The
original pilot still requires byte-identical exports. Neither the exports
nor its hash checks were changed.

The saved settings agree with the tracked configuration. QLoRA used double
quantized NF4 with FP16 compute, microbatch one, gradient accumulation
four, checkpointing, rank 16, alpha 32, dropout 0.05, paged 8-bit AdamW,
three epochs, learning rate 0.0002 and seed 20261121. The completion cap
was 1,024. Training recorded 36 steps and 6,373,113,856 peak allocated bytes
on an RTX 3070. Reserved memory is a separate allocator statistic.

### Supervision and serialization

| Action | Examples | Supervised tokens |
| --- | ---: | ---: |
| List payments | 20 | 340 |
| Propose refund | 5 | 277 |
| Final proposal decision | 5 | 269 |
| Final no-refund decision | 15 | 285 |
| Total | 45 | 1,171 |

Immediately after the list, the five proposal targets cover 277 tokens
and the 15 no-refund targets cover 285. The proposal targets account for
49.3% of the supervised tokens at this step. That share alone cannot
establish the loss contribution.

The saved tokenizer reproduced all 45 assistant turns. The longest input
was 912 of 4,096 tokens. Checked prefix boundaries, masked context,
decoded targets, tool delimiters, structured arguments, end tokens and
padding masks. Training and generation both set thinking off. The archived
comparison lacks actual generation inputs, so exact runtime serialization
parity cannot be proved from these checks.

[Training code](../training/qlora.py) passes one example per assistant turn
to the standard Trainer without a class sampler. In the installed
Transformers 4.52.4 source, the default sampler is random. Trainer inspects
the underlying forward signature. Qwen3 accepts loss kwargs, so the normal
path counts labels other than -100 across the accumulation group, sums
causal cross-entropy and divides by that group's valid label count.
Without a count the loss helper takes the mean. The run did not save
batch order, per-action losses or gradient contributions.

## Hypotheses, probes and limits

All five training positives describe the later capture without an ID.
All five validation positives refer to a payment ID. Training negatives
sometimes disclose an earlier failure or refund. One template per family
and split makes wording a possible shortcut. Other explanations include
the relative weight of different decisions and differences in actual tool
results at inference. The saved evidence cannot establish a cause.

[Development probes](../scripts/evaluation_probes.py) fix the request and
change just the second invoice. They also keep each payment pair fixed
while changing wording or reversing presentation order. The PostgreSQL
test checks both captures with the backend's eligibility policy for all
six variants. These are design checks with fresh synthetic inputs. There
is no new model score.

A future experiment requires owner approval. First capture comparable
synthetic tool inputs and outputs at the decision boundary. If the
serialization checks still pass, isolate one change to post-list action
weighting. Keep records, model, validation, seed and steps fixed. Verify
the reduction on miniature synthetic batches before considering training.

The validation set has been examined repeatedly. An earlier test accessed
reserved definitions. No held-out model evaluation was reported. Feature 8
did not open those definitions, select a model, tune a prompt, retrain or
publish anything.
