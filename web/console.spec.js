import { test, expect } from "@playwright/test";
import { existsSync, writeFileSync } from "node:fs";

const url = process.env.CONSOLE_URL;
if (!url || !/^http:\/\/127\.0\.0\.1:\d+$/.test(url))
  throw Error("Use scripts.browser_checks");
test.use({
  channel: process.env.EDGE_CHANNEL,
  viewport: { width: 1440, height: 900 },
});
test.setTimeout(60000);
const scenario = process.env.SCENARIO;
const button = (page, name) => page.getByRole("button", { name, exact: true });
async function correctEvidence() {
  const signal = process.env.CORRECTION_SIGNAL;
  writeFileSync(signal, "", { flag: "wx" });
  await expect.poll(() => existsSync(signal)).toBe(false);
}
async function refreshVisible(page) {
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
}
async function fits(page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
}
test(scenario, async ({ page, browser }) => {
  await page.goto(url + "/console/");
  await expect(page.getByText("No cases yet")).toBeVisible();
  await fits(page);
  if (scenario === "duplicate") {
    await page.getByLabel("Search cases").fill("test");
    await expect(page).toHaveURL(/q=test/);
    await page.getByLabel("Search cases").clear();
    await page.route(
      "**/api/v1/cases?*",
      (route) =>
        route.fulfill({ status: 503, json: { detail: "Temporary outage" } }),
      { times: 1 },
    );
    await button(page, "Refresh").click();
    await expect(page.getByRole("alert")).toContainText("Temporary outage");
    await button(page, "Retry").click();
    await expect(page.getByText("No cases yet")).toBeVisible();
  }
  await button(page, "New case").focus();
  await page.keyboard.press("Enter");
  await page
    .getByLabel("Customer request")
    .fill("Two CAD 29.00 charges on my account");
  await button(page, "Create case").click();
  await button(page, "Investigate").click();
  await expect(page.getByText("Investigating", { exact: true })).toBeVisible();
  const detail = page.url();
  const api = url + "/api/v1";
  const get = async (path) =>
    (
      await page.request.get(api + path, {
        headers: { "X-Demo-Persona": "analyst" },
      })
    ).json();
  const id = detail.split("/").pop();
  const before = await get("/cases/" + id);
  await page.reload();
  await expect(page.getByText("Completed", { exact: true })).toBeVisible({
    timeout: 18000,
  });
  const after = await get("/cases/" + id);
  expect(after.latest_run_id).toBe(before.latest_run_id);
  expect(await get("/refunds")).toHaveLength(0);
  await fits(page);
  if (scenario === "duplicate" && !process.env.CI) {
    await page.screenshot({ path: "preview/case.png", fullPage: true });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await fits(page);
  if (scenario === "duplicate" && !process.env.CI) {
    await page.screenshot({ path: "preview/mobile.png", fullPage: true });
  }
  await expect(button(page, "Approve")).toHaveCount(0);
  if (scenario === "separate") {
    await expect(page.getByText("No refund", { exact: true })).toBeVisible();
    expect(await get("/proposals")).toHaveLength(0);
    await page.goBack();
    await expect(page.getByText("Case queue")).toBeVisible();
    await page.route("**/api/v1/me", (route) =>
      route.fulfill({ status: 401, json: {} }),
    );
    await page.reload();
    await expect(
      page.getByRole("alert").or(page.getByRole("status")),
    ).toContainText("Sign in");
    return;
  }
  const proposal = after.proposal_id;
  expect(proposal).toBeTruthy();
  const endpoint = api + "/proposals/" + proposal + "/approve";
  const denied = await page.request.post(endpoint, {
    headers: {
      "X-Demo-Persona": "analyst",
      "Idempotency-Key": "analyst-denied",
    },
    data: { expected_version: 1 },
  });
  expect(denied.status()).toBe(403);
  async function reviewer() {
    const r = await browser.newPage();
    await r.goto(url + "/console/");
    await r.getByLabel("Demo persona").selectOption("reviewer");
    await expect(r.getByLabel("Demo persona")).toHaveValue("reviewer");
    await r.getByRole("link", { name: "Review", exact: true }).click();
    await r.locator("a.list").click();
    await expect(button(r, "Approve")).toBeVisible();
    return r;
  }
  const r = await reviewer();
  const proposalPath = "/proposals/" + proposal;
  const original = await get(proposalPath);
  const submitted = [];
  r.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/approve"))
      submitted.push({ url: request.url(), body: request.postDataJSON() });
  });
  async function reinvestigate() {
    await page.reload();
    await button(page, "Investigate").click();
    await expect(page.getByText("Pending", { exact: true })).toBeVisible({ timeout: 18000 });
    const next = await get("/cases/" + id);
    expect(next.latest_run_id).not.toBe(before.latest_run_id);
    expect(next.proposal_id).toBeTruthy();
    expect(next.proposal_id).not.toBe(proposal);
    return get("/proposals/" + next.proposal_id);
  }
  if (scenario === "replacement") {
    await r.goto(detail);
    await button(r, "Approve").click();
    await expect(r.getByRole("dialog")).toContainText("CAD 29.00");
    const rival = await reviewer();
    await button(rival, "Reject").click();
    await rival.getByLabel("Reason").selectOption("other");
    await button(rival, "Confirm reject").click();
    await expect(rival.getByText("Rejected", { exact: true })).toBeVisible();
    await correctEvidence();
    const next = await reinvestigate();
    expect(next.amount_cents).toBe(4900);
    await refreshVisible(r);
    await expect(r.locator(".decision h3")).toHaveText("CAD 49.00");
    await expect(r.getByRole("dialog")).toHaveCount(0);
    expect(submitted).toEqual([]);
    expect(await get("/refunds")).toEqual([]);
    await button(r, "Approve").click();
    await expect(r.getByRole("dialog")).toContainText("CAD 49.00");
    const nextEndpoint = `${api}/proposals/${next.id}/approve`;
    const response = r.waitForResponse(nextEndpoint);
    await button(r, "Confirm approve").click();
    const receipt = await (await response).json();
    expect(submitted).toEqual([{ url: nextEndpoint, body: { expected_version: next.version } }]);
    expect(receipt).toMatchObject({
      proposal_id: next.id, payment_id: next.payment_id, amount_cents: 4900, currency: "CAD",
    });
    expect(await get("/refunds")).toEqual([receipt]);
    expect(await get(proposalPath)).toMatchObject({ status: "rejected", refund: null });
    expect((await get("/proposals/" + next.id)).refund).toEqual(receipt);
    await rival.close();
  } else if (scenario === "stale") {
    const other = await reviewer();
    await button(other, "Approve").click();
    await button(r, "Approve").click();
    await correctEvidence();
    const conflict = r.waitForResponse(endpoint);
    await button(r, "Confirm approve").click();
    expect((await conflict).status()).toBe(409);
    expect(submitted).toEqual([{ url: endpoint, body: { expected_version: original.version } }]);
    const stale = await get(proposalPath);
    expect(stale).toMatchObject({
      status: "pending", version: original.version, evidence_version: original.evidence_version,
      stale_reason: "proposal_stale", refund: null,
    });
    async function blocked(view) {
      await expect(view.getByText(/Approval blocked:/)).toBeVisible();
      await expect(view.getByRole("dialog")).toHaveCount(0);
      await expect(button(view, "Approve")).toHaveCount(0);
      await expect(button(view, "Invalidate")).toBeEnabled();
    }
    await blocked(r);
    await refreshVisible(other);
    await blocked(other);
    await other.close();
    await r.reload();
    await blocked(r);
    await r.goto(detail);
    await blocked(r);
    await button(r, "Invalidate").click();
    await button(r, "Confirm invalidate").click();
    await expect(r.getByText("Invalidated", { exact: true })).toBeVisible();
    expect(await get(proposalPath)).toMatchObject({ status: "invalidated", decision_reason: "proposal_stale" });
    const fresh = await reinvestigate();
    expect(fresh.evidence_version).toBe(stale.current_evidence_version);
    expect(await get("/refunds")).toEqual([]);
  } else if (scenario === "reject") {
    await button(r, "Reject").click();
    await r.getByLabel("Reason").selectOption("not_a_duplicate");
    await button(r, "Confirm reject").click();
    await expect(r.getByText("Rejected", { exact: true })).toBeVisible();
    expect(await get("/refunds")).toHaveLength(0);
  } else {
    const rival = await reviewer();
    const staleTab = await reviewer();
    const rivalPosts = [];
    rival.on("request", (request) => {
      if (request.method() === "POST") rivalPosts.push(request.url());
    });
    await button(staleTab, "Approve").click();
    await button(rival, "Approve").click();
    await expect(rival.getByRole("dialog")).toBeVisible();
    await button(r, "Approve").click();
    await expect(r.getByRole("dialog")).toContainText(
      "Approve simulated refund of CAD 29.00?",
    );
    await button(r, "Cancel").click();
    await button(r, "Approve").click();
    const sent = r.waitForResponse(endpoint);
    await button(r, "Confirm approve").click();
    const approved = await sent;
    const req = approved.request();
    const receipt = await approved.json();
    expect(submitted).toEqual([{ url: endpoint, body: { expected_version: original.version } }]);
    expect(receipt).toMatchObject({
      proposal_id: proposal, payment_id: original.payment_id, amount_cents: 2900, currency: "CAD",
    });
    await expect(r.getByText("Simulated refund receipt")).toBeVisible();
    await refreshVisible(rival);
    await expect(rival.getByText("Simulated refund receipt")).toBeVisible();
    await expect(rival.getByRole("dialog")).toHaveCount(0);
    await expect(button(rival, "Approve")).toHaveCount(0);
    expect(rivalPosts).toEqual([]);
    const conflict = staleTab.waitForResponse(endpoint);
    await button(staleTab, "Confirm approve").click();
    expect((await conflict).status()).toBe(409);
    await expect(staleTab.locator(".receipt")).toContainText("CAD 29.00");
    await expect(button(staleTab, "Approve")).toHaveCount(0);
    await staleTab.close();
    await correctEvidence();
    await r.reload();
    async function checkReceipt(view) {
      await expect(view.locator(".receipt")).toContainText("CAD 29.00");
      await expect(view.locator("h3")).toHaveText("CAD 29.00");
      await expect(view.getByText("Current payment", { exact: true })).toBeVisible();
      await expect(view.getByText("USD 49.00", { exact: true })).toBeVisible();
      await view.locator(".receipt").getByTitle("Expand reference").click();
      await expect(view.locator(".receipt")).toContainText(receipt.id);
    }
    await checkReceipt(r);
    await r.getByRole("link", { name: "Review", exact: true }).click();
    await r.getByRole("link", { name: "Proposal history" }).click();
    for (const view of [r, rival]) {
      if (view === rival)
        await rival.getByLabel("Demo persona").selectOption("auditor");
      await expect(view.getByRole("heading", { name: "Proposal history" })).toBeVisible();
      const row = view.locator(`a.list[href$="/${proposal}"]`);
      await expect(row).toContainText("CAD 29.00");
      await expect(row).not.toContainText("USD 49.00");
      await row.click();
      await checkReceipt(view);
    }
    const replay = await r.request.post(endpoint, {
      headers: {
        "X-Demo-Persona": "reviewer",
        "Idempotency-Key": req.headers()["idempotency-key"],
      },
      data: req.postDataJSON(),
    });
    expect(replay.headers()["idempotent-replayed"]).toBe("true");
    expect(await replay.json()).toEqual(receipt);
    expect(await get("/refunds")).toEqual([receipt]);
    expect((await get(proposalPath)).refund).toEqual(receipt);
    await rival.close();
  }
  await r.close();
});
