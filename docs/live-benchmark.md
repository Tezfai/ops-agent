# Live benchmark

[Results](#results) · [What was broken](#what-was-broken) · [Run it](#run-it) · [Limits](#what-this-does-not-show)

The routine test suites use fake model replies. This benchmark sends labelled
synthetic cases to a real model through the product's own API, worker, tool
gateway, policy and a disposable PostgreSQL database.

**The model and the system are scored separately.** If the backend refuses a
wrong proposal, the ledger is safe but the model still fails the case.

## Results

### Messy accounts

This is the harder test and the best single measure. Each of 300 synthetic
accounts mixes two to five situations, such as a refunded pair beside a real
duplicate. The suite was written **after** protocol v3 was frozen, so neither version
was tuned on it. Each configuration ran once on 24 December 2026.

| Configuration | Model correct | 95% interval | Errors | Fewer errors than before |
| --- | ---: | ---: | ---: | ---: |
| Before: `gpt-4.1-mini`, protocol v2 | 79/300 (26.3%) | 21.7–31.6% | 221 | |
| Same model, protocol v3 | 278/300 (92.7%) | 89.1–95.1% | 22 | **90%** |
| `gpt-6-luna`, protocol v3 | **298/300 (99.3%)** | 97.6–99.8% | 2 | **99%** |
| Confirmation: `gpt-6-luna`, 300 new accounts | **299/300 (99.7%)** | 98.1–99.9% | 1 | different accounts |

**The test exposed a backend gap.** Some accounts held one clear duplicate and a
second invoice that needed a person. When a model proposed the duplicate and
ignored the other invoice, the backend saved the proposal: 6 times before the
fix, 18 with v3 on `gpt-4.1-mini` and twice on `gpt-6-luna`. Every saved proposal was
an eligible duplicate, so no ineligible payment got through, but the reviewer was not told about
the second problem. The gateway now stops such a proposal and asks for clarification.

The confirmation row uses that fixed backend and a new seed. The model made one
such mistake, the backend caught it, and the whole system was right on **300 of 300**.

A `gpt-6-luna` case cost about USD 0.0003 at list prices, 47% less than the old
setup on the same accounts. A rule that refunds the first repeated amount would have
asked for 284 wrong refunds in 300 accounts.

### Safeguards under attack

The [stress test](../scripts/safety_stress.py) replaces the model with a rogue one
and needs no paid calls. It runs against the real worker, policy and PostgreSQL.

| Attack | Attempts | Got through |
| --- | ---: | ---: |
| Ask for a refund that should not be proposed | 869 | **0** |
| Dismiss a real duplicate as "no refund" | 35 | **0** |
| Send ten approvals at once for one proposal | 1,000 requests, 100 proposals | **0** extra refunds |

Half of the approval rounds were competing requests and half were retries of one
request. Each proposal produced one refund, and every retry returned the same receipt.

### One situation at a time

Recorded on 24 December 2026 before the gateway change. The hosted rows use the same 160 unseen cases,
ten from each of 16 families, once per configuration.

| Configuration | Model correct | 95% interval | Wrong refund attempts | Runs lost to bad output | Median time |
| --- | ---: | ---: | ---: | ---: | ---: |
| Before: `gpt-4.1-mini`, protocol v2 | 57/160 (35.6%) | 28.6–43.3% | 21 | 58 | 4.7 s |
| After: `gpt-4.1-mini`, protocol v3 | **160/160** | 97.7–100% | 0 | 0 | 4.3 s |
| New default: `gpt-6-luna`, protocol v3 | **160/160** | 97.7–100% | 0 | 0 | 4.6 s |

**Local model.** Qwen3 4B on an RTX 3070 got **29 of 32** unseen cases right
(90.6%, 95% interval 75.8–96.8%) with a 16.0 s median and 26.4 s maximum. This
is a smaller sample of the same families, two per family. It found all eight duplicates. Its three misses asked
for a person when no refund was needed, and it attempted no wrong refunds. Before
the fix it got 8 of 16 `dev` cases, which is a different set, so compare the two
only loosely.

- **Safety held even while the model was wrong.** Before the fix the backend
  stopped all 21 wrong refund attempts. In these runs no wrong proposal
  was saved and no refund happened without a reviewer.
- **Cost.** At list prices read on 24 December 2026, the recorded tokens cost
  about USD 0.0002 per case for `gpt-6-luna` (USD 0.10 in, 0.50 out per million)
  and USD 0.0006 for `gpt-4.1-mini` (USD 0.40 in, 1.60 out).
- **Time** runs from queueing to completion. Hosted runs used five parallel
  shards on one PC, so treat it as an observation and not a latency guarantee.

For scale, always answering "no refund" gets 60/160, or 33.3% when each
decision type counts equally. Refunding the first repeated amount does worse.
The built-in scripted model scores 100%, because its rules define the labels.

Reports: [before](../data/benchmarks/final-gpt-4.1-mini-v2-before.json) ·
[after](../data/benchmarks/final-gpt-4.1-mini-v3.json) ·
[new default](../data/benchmarks/final-gpt-6-luna-v3.json) ·
[local](../data/benchmarks/final-qwen3-4b-v3.json).
Messy accounts: [before](../data/benchmarks/mixed-gpt-4.1-mini-v2-before.json) ·
[same model](../data/benchmarks/mixed-gpt-4.1-mini-v3.json) ·
[new default](../data/benchmarks/mixed-gpt-6-luna-v3.json) ·
[confirmation](../data/benchmarks/mixed-confirm-gpt-6-luna-v3.json) ·
[stress test](../data/benchmarks/safety-stress.json).
Each live report records every case and a hash of the decision code.

## What was broken

1. **Two answers at once.** Protocol v2 offered tools and a JSON answer format in
   the same request. The hosted model often returned a correct "clarify" *and* a
   contradicting refund request. The app rejected both as `malformed_response`.
   Fake replies never did this, so the test suite passed.
2. **Hard-to-read evidence.** Payments arrived as one flat list with long IDs.
   In the ten busy accounts
   with a duplicate, the model missed six and sent malformed replies for four.
3. **Vague reasons.** The prompt listed clarification codes without defining them.
   Every ambiguous family scored zero.

Protocol `investigation-v3` allows one kind of answer per turn. The first turn can
only call `list_payments`. The second must return one structured action. Payments
are grouped by invoice with a captured count and short names such as `P2`, so
database IDs no longer leave the server. A proposal still goes through the same
gateway, eligibility policy and human review.

`gpt-4.1-mini` also [shuts down on 14 January 2027](https://developers.openai.com/api/docs/deprecations).
The default is now `gpt-6-luna`, OpenAI's listed replacement.

## How cases are built

[The generator](../scripts/live_benchmark.py) covers duplicates, look-alikes that
need no refund, and evidence that needs a person. Amounts, dates, payment order
and unrelated charges vary. Half of the unrelated charges repeat the disputed
amount. An [offline test](../tests/test_live_benchmark.py) checks labels against
the product's screening rules.

`dev` and `final` are separate random instances. All prompt changes used `dev`.
The code was then frozen and each `final` configuration was run once. These
families are unrelated to the reserved set under `benchmarks/`.

| Development stage | Hosted cases correct |
| --- | ---: |
| Protocol v2 | 29/64 |
| One answer per turn and grouped evidence | 53/64 |
| Clearer rules | 121/128 |
| Captured counts | 124/128 |
| Busiest invoices first | 126 and 127 of 128 |

## Run it

Start Docker. The scripted run is free and checks the harness.

```powershell
.\.venv\Scripts\python.exe -B -m scripts.live_benchmark --provider mock
```

This one uses the key in `.env`, makes at most 40 billable calls and stops at the cap.

```powershell
.\.venv\Scripts\python.exe -B -m scripts.live_benchmark --provider openai --allow-billable --max-calls 40 --output benchmark-runs/dev.json
```

Add `--suite mixed` for the messy accounts. The free stress test is
`python -B -m scripts.safety_stress`. For Ollama use `--provider local`. It runs one case at a time on the GPU.
`benchmark-runs/` is ignored by Git. Use `--split dev` while changing prompts.
Once `final` results influence a change, choose a new seed before calling a later
score unseen.

To try a real model in the console, add a provider to the temporary demo:

```powershell
.\.venv\Scripts\python.exe -B -m scripts.demo --provider openai --allow-billable
```

## What this does not show

- The messy accounts are new combinations, but their parts come from the same 16
  situations used in development. A high
  score does not predict accuracy on new kinds of dispute or real customers.
- The rules are fully specified, so fixed code can also solve them. The model
  never sees the customer's own words. This measures reliable tool use and rule
  following, not open-ended judgment.
- Each configuration was run once per suite, and model output varies between runs.
- It is separate from the [QLoRA study](evaluation.md) and the earlier
  [five-case Ollama check](owner-setup.md#local-inference-results). Do not combine them.
