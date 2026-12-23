// Run via python -B -m scripts.demo --check on its own empty, temporary database.
import { chromium, expect } from "@playwright/test";

const url = process.env.OPS_WALKTHROUGH_URL;
const rehearsal = process.env.OPS_REHEARSAL_ID;
if (!/^http:\/\/127\.0\.0\.1:\d+$/.test(url ?? "") || !/^[a-f0-9]{32}$/.test(rehearsal ?? ""))
  throw Error("Use scripts.demo --check");

const browser = await chromium.launch({
  channel: process.platform === "win32" ? "msedge" : undefined,
});
const options = { viewport: { width: 1440, height: 960 }, timezoneId: "UTC" };
const button = (page, name) => page.getByRole("button", { name, exact: true });
const link = (page, name) => page.getByRole("link", { name, exact: true });

async function capture(page, name) {
  if (process.env.OPS_WALKTHROUGH_CAPTURE !== "1") return;
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({
    path: "preview/" + name + ".jpg",
    quality: 90,
    animations: "disabled",
  });
}

async function checkWidth(page, width) {
  await page.setViewportSize({ width, height: width < 500 ? 844 : 960 });
  await page.evaluate(() => document.fonts.ready);
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
}

async function investigate(analyst, request, decision, sample = false) {
  await button(analyst, sample ? "Use sample request" : "New case").click();
  const text = analyst.getByLabel("Customer request");
  if (sample) await expect(text).toHaveValue(request);
  else await text.fill(request);
  await button(analyst, "Create case").click();
  const provider = analyst.getByLabel("Investigation provider");
  await expect(provider).toHaveValue("mock");
  await expect(provider.locator('option[value="openai"]')).toBeDisabled();
  await expect(provider.locator('option[value="local"]')).toBeDisabled();
  await button(analyst, "Investigate").click();
  await expect(analyst.locator(".investigation h3")).toHaveText(decision, { timeout: 20000 });
  await expect(analyst.locator(".comparison")).toContainText("4 captures of CAD 29.00 · 3 different invoices");
  await expect(button(analyst, "Approve")).toHaveCount(0);
  return analyst.url().split("/").pop();
}

try {
  const analyst = await browser.newPage(options);
  const reviewer = await browser.newPage(options); // Separate storage and cookie jar.
  const read = async (path) => {
    const res = await analyst.request.get(url + "/api/v1/" + path, {
      headers: { "X-Demo-Persona": "analyst" },
      maxRedirects: 0,
    });
    expect(res.status()).toBe(200);
    expect(res.headers()["x-ops-rehearsal"]).toBe(rehearsal);
    return res.json();
  };
  expect(await read("console-config")).toEqual({ demo: true, default_provider: "mock" });
  expect((await read("cases")).items).toEqual([]);
  expect(await read("proposals")).toEqual([]);
  expect(await read("refunds")).toEqual([]);

  await analyst.goto(url + "/console/");
  await expect(analyst.getByLabel("Demo persona")).toHaveValue("analyst");
  await expect(button(analyst, "Use sample request")).toBeVisible();
  await capture(analyst, "start");
  await checkWidth(analyst, 390);
  await capture(analyst, "start-mobile");
  await checkWidth(analyst, 1440);
  const first = await investigate(analyst, "I see two CAD 29.00 charges for the same invoice.", "Proposed", true);
  await expect(analyst.getByRole("list", { name: "Investigation steps" }).locator("li")).toHaveCount(2);
  await capture(analyst, "investigation");
  const detail = await read("cases/" + first);
  const [original, target, otherA, otherB] = detail.evidence;
  expect(original.invoice_id).toBe(target.invoice_id);
  expect(new Set([target.invoice_id, otherA.invoice_id, otherB.invoice_id]).size).toBe(3);
  expect(Date.parse(target.captured_at)).toBeGreaterThan(Date.parse(original.captured_at));
  const proposal = await read("proposals/" + detail.proposal_id);
  expect(proposal).toMatchObject({
    status: "pending", payment_id: target.id, created_by: "local-demo:analyst",
    amount_cents: 2900, currency: "CAD",
  });
  expect(await read("refunds")).toEqual([]);
  expect(await read("proposals")).toHaveLength(1);
  console.log("PASS analyst investigated four captures. One pending proposal, zero refunds.");

  await reviewer.goto(url + "/console/");
  await reviewer.getByLabel("Demo persona").selectOption("reviewer");
  await expect(reviewer.getByLabel("Demo persona")).toHaveValue("reviewer");
  await link(reviewer, "Review").click();
  await reviewer.locator("a.list").click();
  await expect(button(reviewer, "Approve")).toBeEnabled();
  await expect(reviewer.locator(".evidence")).toContainText("2 matching captures of CAD 29.00");
  const pair = reviewer.locator(".paymentGrid").first();
  await expect(pair.locator("article")).toHaveCount(2);
  await expect(pair.locator("article.target")).toContainText(target.id.slice(0, 8).toUpperCase());
  await expect(button(reviewer, "Approve")).toBeInViewport();
  await capture(reviewer, "pending-review");
  for (const width of [320, 390, 768, 1024, 1280, 1440]) {
    await checkWidth(reviewer, width);
    if (width === 390) await capture(reviewer, "review-mobile");
  }
  await button(reviewer, "Approve").click();
  await expect(reviewer.getByRole("dialog")).toContainText(target.id);
  await expect(reviewer.getByRole("dialog")).toContainText("CAD 29.00");
  expect(await read("refunds")).toEqual([]);
  await button(reviewer, "Confirm approve").click();
  const receipt = reviewer.locator(".receipt");
  await expect(receipt).toContainText("CAD 29.00");
  const approved = await read("proposals/" + proposal.id);
  expect(approved).toMatchObject({
    status: "approved", decided_by: "local-demo:reviewer",
    refund: { proposal_id: proposal.id, payment_id: target.id, amount_cents: 2900, currency: "CAD" },
  });
  await reviewer.reload();
  await receipt.getByTitle("Expand reference").click();
  await expect(receipt).toContainText(approved.refund.id);
  await expect(button(reviewer, "Approve")).toHaveCount(0);
  expect(await read("refunds")).toEqual([approved.refund]);
  await link(reviewer, "Review").click();
  await link(reviewer, "Proposal history").click();
  await expect(reviewer.locator("a.list")).toHaveCount(1);
  await reviewer.locator("a.list").click();
  await expect(receipt).toContainText("CAD 29.00");
  await capture(reviewer, "approved-receipt");
  await checkWidth(reviewer, 390);
  await receipt.getByTitle("Expand reference").click();
  await expect(receipt).toContainText(approved.refund.id);
  await checkWidth(reviewer, 320);
  await checkWidth(reviewer, 1440);
  const decisions = (await read("cases/" + first + "/events")).items
    .filter(event => event.action === "proposal_approved");
  expect(decisions).toMatchObject([{
    actor_id: "local-demo:reviewer", target_id: proposal.id, outcome: "committed",
  }]);
  console.log("PASS reviewer confirmed. Reload and history agree with the sole ledger entry.");

  await link(analyst, "Cases").click();
  const second = await investigate(analyst, "Please check the two CAD 29.00 charges on different invoices.", "No refund");
  const next = await read("cases/" + second);
  expect(second).not.toBe(first);
  expect(next.proposal_id).toBeNull();
  expect(next.evidence.filter(p => p.refunded).map(p => p.id)).toEqual([target.id]);
  expect((await read("proposals")).map(p => p.id)).toEqual([proposal.id]);
  expect(await read("refunds")).toEqual([approved.refund]);
  console.log("PASS equal amounts on separate invoices. No new proposal or refund.");

  await link(analyst, "Cases").click();
  await expect(analyst.locator("a.row")).toHaveCount(2);
  await capture(analyst, "queue");
  const search = analyst.getByLabel("Search cases");
  await search.fill("#" + first.slice(0, 8).toUpperCase());
  await expect(analyst.locator("a.row")).toHaveCount(1);
  await expect(analyst.locator("a.row")).toHaveAttribute("href", new RegExp(first));
  await button(analyst, "Clear filters").click();
  await expect(analyst.locator("a.row")).toHaveCount(2);
  await link(analyst, "Evaluations").click();
  await expect(analyst.locator(".score.base")).toContainText("5/20 cases passed");
  await expect(analyst.locator(".score.tuned")).toContainText("15/20 cases passed");
  await expect(analyst.getByText("50%", { exact: true })).toHaveCount(2);
  await analyst.getByLabel("Outcome change").selectOption("loss");
  await expect(analyst.getByLabel("Paired case", { exact: true }).locator("option")).toHaveCount(5);
  console.log("PASS five regressions and equal balanced scores in the archived comparison.");
} finally {
  await browser.close();
}
