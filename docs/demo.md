# A three-minute tour of Ops Agent

[Start here](../README.md#operator-console) · [How decisions work](architecture.md) · [Reproduction and scoring](evaluation.md)

Four successful payments have the same amount. Can you identify the
one that qualifies for a simulated refund? Run this tour in order.
The first approval changes what the second investigation will see.

| Checkpoint | What you should see | Total refunds |
| --- | --- | ---: |
| First investigation | One pending proposal on the repeated invoice | 0 |
| Reviewer confirms | One approved proposal with a receipt | 1 |
| Page reload | The same receipt ID in history | 1 |
| Second investigation | No new proposal | 1 |

## Before the clock starts

This tour uses the **scripted model**. To use a real one, add
[a provider option](live-benchmark.md#run-it) to the launcher. For local inference follow
the [Ollama setup and results](owner-setup.md#local-inference-results)
and select **Local model** in both cases. The three-minute estimate
applies to the scripted tour. Local investigations take longer.

After the [first build](../README.md#operator-console), start Docker Desktop
and run `./scripts/dev.ps1 demo` at the repository root. Wait for the URL.
Open [the local console](http://127.0.0.1:8000/console/) in a fresh tab.
Check **Local demo**, **Analyst**, **Default provider · mock** and an empty
queue. The launcher starts its own worker. Do not start a second one.

If a case stays queued, check `/health/worker` on the printed local origin.
`/health/ready` alone only checks the database and schema in demo mode.
See [worker alerts](operations.md#monitor-the-worker-separately) before
retrying. Keep the demo on loopback with `TRUSTED_PROXY_IPS` empty.

<details>
<summary>Preview the desktop and mobile layouts</summary>

![Empty desktop queue with the sample request action](images/start.jpg)

[Mobile queue](images/start-mobile.jpg) · [Mobile review](images/review-mobile.jpg)

</details>

Each launch has a fresh, temporary database. If a previous rehearsal is
still running, stop it with Ctrl+C and start another. Do not reset the
persistent demo. All amounts, identities and references are synthetic.

## 0:00–0:45 · Investigate the pair

1. Choose **Use sample request**. The editable draft reads
   `I see two CAD 29.00 charges for the same invoice.` Keep the prefilled
   customer ID. No case exists until you submit the form.
2. Choose **Create case**, keep **Simulation · scripted model** selected
   and choose **Investigate**. Wait for **Proposed** and **Pending**.
3. Find **List payments** and **Propose refund** in the run. Compare the
   four CAD 29.00 captures across three invoices. Expand the
   short references. Payments `A8648F77` and `6FCCEE3B` share invoice
   `4F90B07C`. Both match the invoice amount and payment method. The
   second capture occurred later. It is the proposed target.

![Analyst view with payment evidence and the investigation steps](images/investigation.jpg)

> **Takeaway** · The worker listed payments and requested a proposal. The server
checked the evidence. The analyst can inspect it, and there is still no
refund.

## 0:45–1:40 · Make the human decision

Switch **Demo persona** to **Reviewer**, open **Review** and choose the
only pending proposal. Under **Payment evidence**, compare the two cards
for the target invoice. Confirm the highlighted later payment, its invoice,
the absence of a prior refund and the initiating analyst. On a narrow
screen, **Go to proposal** follows the pair and skips the other invoices.

![Reviewer comparing the original and later synthetic captures on invoice 4F90B07C](images/pending-review.jpg)

Choose **Approve**. Compare the full payment ID and CAD 29.00 in the
dialog before choosing **Confirm approve**. Expand the reference under
**Simulated refund receipt**. Refresh the page, expand it again and match
the ID. Open **Review → Proposal history** and select the sole approved
entry. Point out the analyst, reviewer, new version and receipt. The
receipt ID changes between rehearsals.

![Approved proposal history showing the reviewer and original CAD 29.00 receipt](images/approved-receipt.jpg)

> **Takeaway** · The server checked the proposal again at approval. A repeated
request can recover this receipt. A second reviewer cannot issue a
second refund for the same payment.

## 1:40–2:20 · Check the other invoices

Switch back to **Analyst**. Choose **New case** and enter
`Please check the two CAD 29.00 charges on different invoices.`
Create the case and investigate again. Show **No refund** and the absence
of a new proposal. The last two payments have different invoice references.
Return to [Cases](images/queue.jpg). Both cases are resolved. Search for
the first case's short reference, including the `#`, then clear the filter.

> **Takeaway** · The script checks all four payments for this customer. The earlier
duplicate now has a prior refund. Each remaining invoice has one capture.
Matching amounts alone are insufficient.

Order matters. The scripted provider examines the payment list and does
not select an invoice from the wording of a ticket. The separate-invoice
test in `./scripts/dev.ps1 browser` also exercises just the two unrelated
payments without a prior refund.

## 2:20–3:00 · Explain the model result

Open **Evaluations → Matched validation**. Compare 5/20 with 15/20.
Select **5 regressions** and inspect an eligible pair.

> **Takeaway** · The adapter passed the 15 negative cases and missed every one
of the five eligible duplicates. Weight the two groups equally and both
models score 50%. That is why the adapter stays experimental.

These are historical, verified observations. Opening this view runs no
model. For an example of a block, show the **Blocked proposals** row and
identify it as **recorded validation evidence**. Fourteen ineligible
base-model attempts were refused. A block protected the ledger, but the
model still failed the case. The archive lacks the original tool arguments.
Do not present a reconstructed call as a live event.

## Prove the ledger count

History lists decisions. To inspect the actual refund row in the **same
session**, run this optional read-only PowerShell check in a second terminal
before stopping the demo. Adjust the port if necessary.

~~~powershell
$headers = @{ 'X-Demo-Persona' = 'reviewer' }
$ledger = Invoke-RestMethod 'http://127.0.0.1:8000/api/v1/refunds' -Headers $headers
if (@($ledger).Count -ne 1) { throw 'Expected one simulated refund' }
$ledger | Select-Object id, proposal_id, payment_id, amount_cents, currency
~~~

Expect the full receipt ID from the screen, the proposal and payment IDs,
`2900` cents and `CAD`. Stop the launcher with Ctrl+C when finished.

For independent verification run `./scripts/dev.ps1 demo-check`. This starts
a **different** disposable session. [Playwright](../web/demo-check.mjs)
uses separate analyst and reviewer contexts, checks the empty ledger before
confirmation, matches the approval audit actor and target, checks the full
receipt after reload and history navigation, and confirms the ledger still
has one row after the second case. The last check opens the archived
comparison and verifies the five regressions.

## If your result differs

| Symptom | Next check |
| --- | --- |
| The console opens with old cases | Verify the port printed by the temporary launcher. A saved demo can contain earlier decisions. |
| The reviewer cannot confirm | Open the linked case and compare both captures. If the evidence changed, reload the proposal and follow the available review actions. |
| The second case proposes a refund | Check whether the first approval has a receipt in this same session. Do not approve a second time to test a retry. |
| An evaluation is unavailable | Check the [archive verification steps](evaluation.md#inspect-the-results). The catalog does not need model credentials. |

<details>
<summary>Maintainers · Refresh the screenshots</summary>

The seven screenshots came from one local Edge rehearsal in UTC.
The console uses the browser's time zone. Your displayed times may differ.
To capture new copies after a build, run
`.\.venv\Scripts\python.exe -B -m scripts.demo --check --capture`.
The command writes only the rehearsal images under ignored `web/preview/`.
Review them for synthetic content before copying the seven JPEGs to
`docs/images/`. Keep the investigation, decision and receipt from the
same session so the references agree.

</details>
