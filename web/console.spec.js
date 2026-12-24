import { test, expect } from "@playwright/test";
import { existsSync, writeFileSync } from "node:fs";

const url = process.env.CONSOLE_URL;
if (!url || !/^http:\/\/127\.0\.0\.1:\d+$/.test(url))
  throw Error("Use scripts.browser_checks");
test.use({
  channel: process.env.EDGE_CHANNEL,
  viewport: { width: 1440, height: 900 },
});
test.setTimeout(90000);
const scenario = process.env.SCENARIO;
const button = (page, name) => page.getByRole("button", { name, exact: true });
async function correctEvidence() {
  const signal = process.env.CORRECTION_SIGNAL;
  writeFileSync(signal, "", { flag: "wx" });
  await expect.poll(() => existsSync(signal)).toBe(false);
}
async function refreshVisible(page) {
  await page.evaluate(() =>
    document.dispatchEvent(new Event("visibilitychange")),
  );
}

// Playwright routes deliver headers and body together. Give the idle check
// a real response stream and wait for the console to start reading its body.
async function holdIdleDenial(page) {
  const stream = await page.evaluateHandle(() => {
    const { promise: reading, resolve } = Promise.withResolvers();
    const original = window.fetch;
    window.fetch = async (path, options) => {
      if (path !== "/api/v1/me") return original(path, options);
      window.fetch = original;
      const body = new ReadableStream({ pull: resolve }, { highWaterMark: 0 });
      return new Response(body, { status: 401 });
    };
    return { reading };
  });
  await page.clock.fastForward(61000);
  await stream.evaluate(async ({ reading }) => {
    await reading;
  });
  return async () => {
    await stream.evaluate(async ({ reading }) => {
      const controller = await reading;
      controller.enqueue(new TextEncoder().encode("{}"));
      controller.close();
    });
    await stream.dispose();
  };
}

async function fits(page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
}
async function expectRunSource(panel, requested, reported, prompt, actor, revision) {
  await expect(panel.locator("dt, dd")).toHaveText([
    "Requested model", requested,
    ...(revision ? ["Requested revision", revision] : []),
    "Last reported model", reported,
    "Prompt version", prompt,
    "Initiated by", actor,
  ]);
}

test(scenario, async ({ page, browser }) => {
  const local = scenario === "local";
  const source = local ? "local" : "mock";
  await page.goto(url + "/console/");
  await expect(page.getByText("No cases yet")).toBeVisible();
  await expect(page.locator(".meta")).toContainText("Default provider · " + source);
  await fits(page);
  if (scenario === "duplicate") {
    if (!process.env.CI) {
      await page.screenshot({ path: "preview/queue-empty.png", fullPage: true });
    }
    await button(page, "New case").press("Enter");
    await page.keyboard.press("Escape");
    await expect(button(page, "New case")).toBeFocused();
    await button(page, "Use sample request").click();
    const draft = page.getByLabel("Customer request");
    await expect(draft).toHaveValue(/CAD 29/);
    await draft.fill("   ");
    await expect(button(page, "Create case")).toBeDisabled();
    await button(page, "Cancel").click();
    await expect(button(page, "Use sample request")).toBeFocused();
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
  const creation = page.waitForRequest(
    (req) => req.method() === "POST" && req.url().endsWith("/cases"),
  );
  await button(page, "Create case").click();
  const investigation = page.locator(".investigation");
  await expect(investigation).toContainText("Ready to investigate");
  await expect(investigation.locator("dl")).toHaveCount(0);
  const provider = page.getByLabel("Investigation provider");
  await expect(provider).toHaveValue(source);
  const localOption = provider.locator('option[value="local"]');
  if (local) await expect(localOption).toBeEnabled();
  else await expect(localOption).toBeDisabled();
  await expect(provider.locator('option[value="openai"]')).toBeDisabled();
  const enqueue = page.waitForResponse(
    (res) => res.url().endsWith("/runs") && res.status() === 202,
  );
  await button(page, "Investigate").press("Enter");
  expect((await enqueue).request().postDataJSON()).toEqual({ provider: source });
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
  expect(before.latest_run_id).toBeTruthy();
  expect(before.latest_run_id).toBe((await (await enqueue).json()).id);
  await expect
    .poll(async () => (await get("/cases/" + id)).latest_run_state)
    .toBe("running");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Running" })).toBeVisible();
  await expect(investigation).toContainText(local ? "Local model" : "Simulation · scripted model");
  await expectRunSource(
    investigation,
    local ? "fixture-local" : "scripted-v1",
    "Not yet reported",
    local ? "investigation-v3" : "investigation-v1",
    "local-demo:analyst",
    local ? "fixture-v1" : null,
  );
  expect((await get("/cases/" + id)).latest_run_id).toBe(before.latest_run_id);
  writeFileSync(process.env.RELEASE_SIGNAL, "", { flag: "wx" });
  await expect(page.getByText("Completed", { exact: true })).toBeVisible({
    timeout: 18000,
  });
  const after = await get("/cases/" + id);
  expect(after.latest_run_id).toBe(before.latest_run_id);
  await expectRunSource(
    investigation,
    local ? "fixture-local" : "scripted-v1",
    local ? "reported-local" : "scripted-v1",
    local ? "investigation-v3" : "investigation-v1",
    "local-demo:analyst",
    local ? "fixture-v1" : null,
  );
  expect(await get("/refunds")).toHaveLength(0);
  await expect(page.locator(".comparison")).toContainText(
    scenario === "separate" ? "2 different invoices" : "Same invoice",
  );
  await expect(page.locator(".comparison")).toContainText(
    "Same payment method",
  );
  await expect(page.getByText("Invoice total", { exact: true })).toHaveCount(2);
  await fits(page);
  if (scenario === "duplicate" && !process.env.CI) {
    await page.screenshot({ path: "preview/case.png", fullPage: true });
  }
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".mobileModel")).toContainText(
    "Default provider · " + source,
  );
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
    await page.getByLabel("Search cases").fill("charges");
    await page.getByLabel("Case state").selectOption("resolved");
    const filtered = page.url();
    await page.locator("a.row").click();
    await page.getByRole("link", { name: "Case queue" }).click();
    await expect(page).toHaveURL(filtered);
    await expect(page.getByLabel("Search cases")).toHaveValue("charges");
    await expect(page.getByLabel("Case state")).toHaveValue("resolved");
    await page.getByLabel("Search cases").fill("no such case");
    await expect(page.getByText("No matching cases")).toBeVisible();
    await button(page, "Clear filters").click();
    await expect(page.getByLabel("Case state")).toHaveValue("");
    await expect(page.locator("a.row")).toHaveCount(1);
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
    await expect(page.getByText("Pending", { exact: true })).toBeVisible({
      timeout: 18000,
    });
    const next = await get("/cases/" + id);
    expect(next.latest_run_id).not.toBe(before.latest_run_id);
    expect(next.proposal_id).toBeTruthy();
    expect(next.proposal_id).not.toBe(proposal);
    return get("/proposals/" + next.proposal_id);
  }
  async function verifyCommitted(receipt) {
    const events = (await get("/cases/" + id + "/events")).items.filter(
      (e) => e.action === "proposal_approved",
    );
    expect(events).toHaveLength(1);
    expect(events[0]).toMatchObject({
      actor_id: "local-demo:reviewer",
      actor_type: "human",
      target_id: proposal,
      outcome: "committed",
    });
    expect(receipt).toMatchObject({
      proposal_id: proposal,
      payment_id: original.payment_id,
    });
    expect(await get("/refunds")).toEqual([receipt]);
  }
  if (local) {
    await investigation.getByText("Model calls (2)").click();
    await expect(investigation.getByText(/Input tokens 120/)).toHaveCount(2);
    await expect(page.locator("article.target")).toContainText(
      "Proposal target · Target invoice",
    );
    if (!process.env.CI) {
      await page.screenshot({ path: "preview/provider-mobile.png", fullPage: true });
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.screenshot({ path: "preview/provider-case.png", fullPage: true });
    }
    await button(r, "Approve").click();
    const approved = r.waitForResponse(endpoint);
    await button(r, "Confirm approve").click();
    const receipt = await (await approved).json();
    await r.reload();
    await expect(r.locator(".receipt")).toContainText("CAD 29.00");
    await verifyCommitted(receipt);
  } else if (scenario === "race") {
    const other = await reviewer();
    const responses = await Promise.all(
      [r, other].map(async (view) => {
        await button(view, "Approve").press("Enter");
        const response = view.waitForResponse(endpoint);
        await button(view, "Confirm approve").press("Enter");
        return response;
      }),
    );
    expect(responses.map((x) => x.status()).sort()).toEqual([200, 409]);
    for (const view of [r, other]) {
      await expect(view.locator(".receipt")).toContainText("CAD 29.00");
      await expect(button(view, "Approve")).toHaveCount(0);
    }
    await verifyCommitted(
      await responses.find((x) => x.status() === 200).json(),
    );
    await other.close();
  } else if (scenario === "lost") {
    let dropped;
    await r.route(endpoint, async (route) => {
      const response = await route.fetch();
      expect(response.status()).toBe(200);
      dropped = await response.json();
      await route.abort("failed");
    });
    await button(r, "Approve").click();
    await button(r, "Confirm approve").dblclick();
    await expect(r.locator(".receipt")).toContainText("CAD 29.00");
    expect(submitted).toHaveLength(1);
    expect((await get(proposalPath)).refund).toEqual(dropped);
    await r.reload();
    await r.locator(".receipt button").first().click();
    await expect(r.locator(".receipt")).toContainText(dropped.id);
    await verifyCommitted(dropped);
  } else if (scenario === "replacement") {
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
    await expect(r.locator("#decision-result")).toBeFocused();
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
    expect(submitted).toEqual([
      { url: nextEndpoint, body: { expected_version: next.version } },
    ]);
    expect(receipt).toMatchObject({
      proposal_id: next.id,
      payment_id: next.payment_id,
      amount_cents: 4900,
      currency: "CAD",
    });
    expect(await get("/refunds")).toEqual([receipt]);
    expect(await get(proposalPath)).toMatchObject({
      status: "rejected",
      refund: null,
    });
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
    expect(submitted).toEqual([
      { url: endpoint, body: { expected_version: original.version } },
    ]);
    const stale = await get(proposalPath);
    expect(stale).toMatchObject({
      status: "pending",
      version: original.version,
      evidence_version: original.evidence_version,
      stale_reason: "proposal_stale",
      refund: null,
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
    expect(await get(proposalPath)).toMatchObject({
      status: "invalidated",
      decision_reason: "proposal_stale",
    });
    const fresh = await reinvestigate();
    expect(fresh.evidence_version).toBe(stale.current_evidence_version);
    expect(await get("/refunds")).toEqual([]);
  } else if (scenario === "reject") {
    const headers = { "X-Demo-Persona": "analyst" };
    const sibling = (
      await (
        await page.request.post(api + "/cases", {
          headers,
          data: (await creation).postDataJSON(),
        })
      ).json()
    ).id;
    expect(
      (
        await page.request.post(api + "/cases/" + sibling + "/runs", {
          headers,
          data: {},
        })
      ).status(),
    ).toBe(202);
    await expect
      .poll(async () => (await get(proposalPath)).case_ids.sort(), {
        timeout: 18000,
      })
      .toEqual([id, sibling].sort());
    await page.getByRole("link", { name: "Activity", exact: true }).click();
    await page.getByLabel("Search cases").fill("29.00 charges");
    await page.getByLabel("Case state").selectOption("awaiting_review");
    const activity = page.url();
    const target = (which) =>
      activity.replace("#activity", "#activity/" + which);
    await page.locator('a.row[href*="' + id + '"]').click();
    await expect(page).toHaveURL(target(id));
    const siblingLink = page.locator(".decision a");
    await siblingLink.click();
    await expect(page).toHaveURL(target(sibling));
    await page.reload();
    await expect(siblingLink).toHaveAttribute("href", new URL(target(id)).hash);
    await page.goBack();
    await expect(page).toHaveURL(target(id));
    await page.goForward();
    await expect(page).toHaveURL(target(sibling));
    await siblingLink.click();
    await expect(page).toHaveURL(target(id));
    await page.getByRole("link", { name: "Case activity" }).click();
    await expect(page).toHaveURL(activity);
    await button(r, "Reject").click();
    await r.getByLabel("Reason").selectOption("not_a_duplicate");
    await r.keyboard.press("Tab");
    await expect(button(r, "Cancel")).toBeFocused();
    await r.keyboard.press("Tab");
    await expect(button(r, "Confirm reject")).toBeFocused();
    await r.keyboard.press("Enter");
    await expect(r.locator("#decision-result")).toBeFocused();
    await expect(r.getByText("Rejected", { exact: true })).toBeVisible();
    await r.reload();
    await expect(r.getByText("Not a duplicate", { exact: true })).toBeVisible();
    expect((await get(proposalPath)).decision_reason).toBe("not_a_duplicate");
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
    await expect(button(r, "Approve")).toBeFocused();
    await button(r, "Approve").click();
    const sent = r.waitForResponse(endpoint);
    await button(r, "Confirm approve").click();
    const approved = await sent;
    const req = approved.request();
    const receipt = await approved.json();
    expect(submitted).toEqual([
      { url: endpoint, body: { expected_version: original.version } },
    ]);
    expect(receipt).toMatchObject({
      proposal_id: proposal,
      payment_id: original.payment_id,
      amount_cents: 2900,
      currency: "CAD",
    });
    await expect(r.getByText("Simulated refund receipt")).toBeVisible();
    await refreshVisible(rival);
    await expect(rival.getByText("Simulated refund receipt")).toBeVisible();
    await expect(rival.getByRole("dialog")).toHaveCount(0);
    await expect(rival.locator("#decision-result")).toBeFocused();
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
      await expect(
        view.getByText("Current payment", { exact: true }),
      ).toBeVisible();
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
      await expect(
        view.getByRole("heading", { name: "Proposal history" }),
      ).toBeVisible();
      if (view === rival) {
        await expect(rival.getByRole("navigation").getByRole("link")).toHaveText(["History", "Evaluations"]);
      }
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
  if (scenario === "duplicate") {
    // Synthetic shared-session boundary. No real cookies or provider.
    const shared = await browser.newPage();
    let actor = "first",
      denied = 0,
      logout = 403,
      posts = 0,
      hold,
      delay = false;
    let caseRequests = 0;
    const fixture = {
      ...original,
      status: "pending",
      case_ids: [id],
      review_actions: ["approve"],
    };
    const pay = after.evidence.find((x) => x.id === original.payment_id);
    const evidence = [
      ...after.evidence.map((payment, index) => ({
        ...payment,
        captured_at: "2026-12-18T12:00:0" + index + "Z",
      })),
      {
        ...pay,
        id: "other",
        invoice_id: "other",
        method_group: 7,
        invoice_amount_cents: null,
      },
      { ...pay, id: "foreign", currency: "USD" },
    ];
    await shared.route("**/api/v1/console-config", (route) =>
      route.fulfill({ json: { demo: false } }),
    );
    await shared.route(api + "/evaluations", (route) =>
      route.fulfill({ json: { version: 1, reports: [] } }),
    );
    await shared.route("**/api/v1/me", async (route) => {
      if (hold) await hold;
      if (delay) return;
      return route.fulfill(
        denied
          ? { status: denied, json: { reason: "membership_required" } }
          : {
              json: {
                actor_id: actor,
                workspace: actor,
                role: "reviewer",
                csrf_token: "test-only",
              },
            },
      );
    });
    await shared.route(api + proposalPath, (route) =>
      route.fulfill({ json: fixture }),
    );
    await shared.route(api + "/cases/" + id, (route) => {
      caseRequests++;
      return route.fulfill({ json: { evidence } });
    });
    await shared.route(endpoint, (route) =>
      route.fulfill({
        status: 403,
        json: { reason: "capability_denied", detail: "Action denied" },
      }),
    );
    await shared.route("**/auth/logout", (route) => {
      expect(route.request().headers()["x-csrf-token"]).toBe("test-only");
      posts++;
      if (logout === 204) {
        denied = 401;
        return route.fulfill({ status: 204 });
      }
      return route.fulfill({
        status: logout,
        json: { reason: "csrf_required" },
      });
    });
    const open = () => button(shared, "Approve").click();
    const reviewURL = url + "/console/#review/" + proposal;
    fixture.case_ids = [];
    fixture.review_actions = ["approve", "reject"];
    await shared.goto(reviewURL);
    await expect(shared.getByText(/Approval unavailable/)).toBeVisible();
    await expect(shared.locator(".meta")).not.toContainText("mock");
    await expect(button(shared, "Approve")).toHaveCount(0);
    await expect(button(shared, "Reject")).toBeEnabled();
    fixture.case_ids = null;
    fixture.invoice_id = null;
    fixture.created_by = null;
    await shared.reload();
    await expect(shared.getByText("Unknown", { exact: true })).toBeVisible();
    await expect(button(shared, "Approve")).toHaveCount(0);
    await expect(button(shared, "Reject")).toBeEnabled();
    fixture.created_by = original.created_by;
    fixture.invoice_id = original.invoice_id;
    fixture.case_ids = [id];
    fixture.stale_reason = "proposal_stale";
    fixture.review_actions = ["reject", "invalidate"];
    await shared.route(
      api + "/cases/" + id,
      (route) =>
        route.fulfill({
          status: 503,
          json: { detail: "Temporary evidence outage" },
        }),
      { times: 1 },
    );
    await shared.reload();
    await expect(shared.getByRole("alert")).toContainText(
      "Temporary evidence outage",
    );
    await expect(button(shared, "Retry evidence")).toBeVisible();
    await expect(button(shared, "Approve")).toHaveCount(0);
    await expect(button(shared, "Reject")).toBeEnabled();
    await expect(button(shared, "Invalidate")).toBeEnabled();
    fixture.stale_reason = null;
    fixture.review_actions = ["approve", "reject"];
    await shared.route(
      api + "/cases/" + id,
      (route) => route.fulfill({ json: { evidence: [] } }),
      { times: 1 },
    );
    await shared.reload();
    await expect(shared.getByText(/Approval unavailable/)).toBeVisible();
    await expect(button(shared, "Approve")).toHaveCount(0);
    await expect(shared.locator('a[href="#cases/' + id + '"]')).toBeVisible();
    // The target plus a capture from another invoice cannot supply a comparison.
    await shared.route(api + "/cases/" + id, (route) => route.fulfill({
      json: { evidence: [pay, { ...pay, id: "other", invoice_id: "unrelated" }] },
    }), { times: 1 });
    await shared.reload();
    await expect(shared.getByText(/Approval unavailable/)).toBeVisible();
    await expect(button(shared, "Approve")).toHaveCount(0);
    await expect(button(shared, "Reject")).toBeEnabled();
    await shared.reload();
    await expect(shared.getByText(/2 matching captures/)).toBeVisible();
    await expect(shared.getByText(/Different currencies/)).toBeVisible();
    await expect(shared.locator(".comparison")).toContainText(
      "2 different payment methods",
    );
    await expect(shared.getByText("Not recorded")).toBeVisible();
    const times = await shared
      .locator(".evidence dt")
      .filter({ hasText: "Captured" })
      .evaluateAll((nodes) =>
        nodes.map((n) => n.nextElementSibling.textContent),
      );
    expect(times[0]).toBeTruthy();
    expect(times[0]).not.toBe(times[1]);
    await open();
    await button(shared, "Confirm approve").click();
    await expect(shared.getByRole("alert")).toContainText("Action denied");
    await open();
    let release;
    hold = new Promise((resolve) => (release = resolve));
    await refreshVisible(shared);
    await expect(shared.getByText("Checking access…")).toBeVisible();
    await expect(shared.locator(".evidence,dialog")).toHaveCount(0);
    release();
    hold = null;
    await expect(button(shared, "Approve")).toBeVisible();
    await expect(shared.getByRole("alert")).toHaveCount(0);
    await open();
    fixture.status = "approved";
    fixture.refund = { id: proposal, amount_cents: 2900, currency: "CAD" };
    await refreshVisible(shared);
    await expect(shared.locator(".receipt")).toBeVisible();
    await expect(shared.locator("#decision-result")).toBeFocused();
    fixture.status = "pending";
    fixture.refund = null;
    await shared.reload();
    await open();
    fixture.amount_cents = 4900;
    const replacement = "99999999-9999-4999-8999-999999999999";
    fixture.id = replacement;
    await refreshVisible(shared);
    await expect(shared.locator("#decision-result")).toHaveAccessibleName(
      /49.00/,
    );
    await expect(shared.locator("#decision-result")).toBeFocused();
    await expect(shared.getByRole("dialog")).toHaveCount(0);
    expect(fixture.id).toBe(replacement);
    fixture.amount_cents = 2900;
    fixture.id = proposal;
    await shared.reload();
    await expect(button(shared, "Approve")).toBeVisible();
    let finish;
    const pending = new Promise((resolve) => (finish = resolve));
    await shared.route(
      endpoint,
      async (route) => {
        await pending;
        await route.fulfill({
          status: 403,
          json: { reason: "capability_denied", detail: "Old review" },
        });
      },
      { times: 1 },
    );
    await open();
    const sent = shared.waitForRequest(endpoint);
    await button(shared, "Confirm approve").click();
    await sent;
    // A pending modal blocks clicks, but the address bar can still navigate.
    await shared.goto(url + "/console/#evaluations");
    await expect(
      shared.getByRole("heading", { name: "Evaluation report unavailable" }),
    ).toBeVisible();
    const response = shared.waitForResponse(endpoint);
    finish();
    await response;
    actor = "alternate";
    await refreshVisible(shared);
    await expect(shared.locator("aside b")).toHaveText(actor);
    await shared.goBack();
    await expect(button(shared, "Approve")).toBeVisible();
    await expect(shared.getByRole("alert")).toHaveCount(0);
    // Hold an old screen request until logout has failed.
    async function staleCheck() {
      let release;
      const held = new Promise((resolve) => (release = resolve));
      await shared.route(
        api + "/me",
        async (route) => {
          await held;
          try {
            await route.fulfill({ status: 401, json: {} });
          } catch {
            return;
          }
        },
        { times: 1 },
      );
      const started = shared.waitForRequest(api + "/me");
      await button(shared, "Refresh").click();
      await started;
      const failed = shared.waitForEvent("requestfailed", {
        predicate: (request) => request.url() === api + "/me",
      });
      return async () => {
        const done = shared.waitForResponse(
          (r) => r.url() === api + "/me" && r.status() === 401,
        );
        release();
        await Promise.race([done.then((response) => response.finished()), failed]);
      };
    }
    const releaseLate = await staleCheck();
    await button(shared, "Sign out").click();
    await expect(shared.getByRole("alert")).toContainText(
      "Sign-out was not confirmed",
    );
    await expect(shared.locator(".evidence")).toHaveCount(0);
    await releaseLate();
    await expect(button(shared, "Retry sign out")).toBeVisible();
    logout = 503;
    await button(shared, "Retry sign out").click();
    await expect(button(shared, "Retry sign out")).toBeVisible();
    actor = "second";
    await button(shared, "Retry sign out").click();
    await expect(shared.getByRole("alert")).toContainText("Account changed");
    expect(posts).toBe(2);
    await shared.reload();
    await open();
    denied = 403;
    await refreshVisible(shared);
    await expect(button(shared, "End original session")).toBeVisible();
    logout = 204;
    await button(shared, "End original session").click();
    await expect(button(shared, "Sign in")).toBeVisible();
    await expect(shared.locator(".evidence,dialog")).toHaveCount(0);
    denied = 0;
    await shared.reload();
    await open();
    delay = true;
    await refreshVisible(shared);
    await expect(shared.getByRole("alert")).toContainText(
      "Access could not be verified",
      { timeout: 12000 },
    );
    delay = false;
    await button(shared, "Retry").click();
    await open();
    denied = 401;
    await refreshVisible(shared);
    await expect(button(shared, "Sign in")).toBeVisible();
    denied = 0;
    await shared.reload();
    logout = 403;
    await button(shared, "Sign out").click();
    await expect(button(shared, "Retry sign out")).toBeVisible();
    logout = 204;
    await button(shared, "Retry sign out").click();
    await expect(button(shared, "Sign in")).toBeVisible();
    expect(posts).toBe(5);
    denied = 0;
    await shared.reload();
    await expect(button(shared, "Approve")).toBeVisible();
    denied = 403;
    await button(shared, "Sign out").click();
    await expect(button(shared, "End original session")).toBeVisible();
    expect(posts).toBe(5);
    logout = 503;
    await button(shared, "End original session").click();
    await expect(button(shared, "Retry sign out")).toBeVisible();
    logout = 204;
    await button(shared, "Retry sign out").click();
    await expect(button(shared, "Sign in")).toBeVisible();
    expect(posts).toBe(7);
    denied = 0;
    await shared.reload();
    await expect(button(shared, "Approve")).toBeVisible();
    const releaseEarly = await staleCheck();
    await releaseEarly();
    await expect(button(shared, "Sign in")).toBeVisible();
    // The obsolete denial may also arrive before the logout response.
    denied = 0;
    await shared.reload();
    await expect(button(shared, "Approve")).toBeVisible();
    const releaseDuring = await staleCheck();
    let finishLogout;
    const paused = new Promise((resolve) => (finishLogout = resolve));
    await shared.route(
      "**/auth/logout",
      async (route) => {
        await paused;
        await route.fulfill({ status: 403, json: { reason: "csrf_required" } });
      },
      { times: 1 },
    );
    const posted = shared.waitForRequest("**/auth/logout");
    await button(shared, "Sign out").click();
    await posted;
    await releaseDuring();
    await expect(shared.getByRole("status")).toContainText("Signing out");
    finishLogout();
    await expect(button(shared, "Retry sign out")).toBeVisible();
    logout = 403;
    await shared.reload();
    await expect(button(shared, "Approve")).toBeVisible();
    let releaseProposal;
    const heldProposal = new Promise((resolve) => (releaseProposal = resolve));
    await shared.route(
      api + proposalPath,
      async (route) => {
        await heldProposal;
        try {
          await route.fulfill({ json: fixture });
        } catch {
          return;
        }
      },
      { times: 1 },
    );
    const proposalStarted = shared.waitForRequest(api + proposalPath);
    await button(shared, "Refresh").click();
    await proposalStarted;
    const beforeStaleEvidence = caseRequests;
    const proposalFailed = shared.waitForEvent("requestfailed", {
      predicate: (request) => request.url() === api + proposalPath,
    });
    await button(shared, "Sign out").click();
    await expect(button(shared, "Retry sign out")).toBeVisible();
    releaseProposal();
    await Promise.race([
      shared.waitForResponse(api + proposalPath),
      proposalFailed,
    ]);
    await expect(button(shared, "Retry sign out")).toBeVisible();
    expect(caseRequests).toBe(beforeStaleEvidence);
    expect(posts).toBe(8);

    // Drive the actual idle interval without sleeping for a minute.
    await shared.clock.install();
    await shared.reload();
    await open();
    await shared.keyboard.press("Escape");
    await expect(button(shared, "Approve")).toBeVisible();

    let releaseOldIdentity;
    const oldIdentity = new Promise(
      (resolve) => (releaseOldIdentity = resolve),
    );
    await shared.route(
      api + "/me",
      async (route) => {
        await oldIdentity;
        await route.fulfill({
          json: {
            actor_id: actor,
            workspace: actor,
            role: "reviewer",
            csrf_token: "test-only",
          },
        });
      },
      { times: 1 },
    );
    const oldIdentityStarted = shared.waitForRequest(api + "/me");
    await shared.clock.fastForward(61000);
    await oldIdentityStarted;
    await button(shared, "Refresh").click();
    await expect(button(shared, "Approve")).toBeVisible();
    const oldIdentityFinished = shared.waitForResponse(api + "/me");
    releaseOldIdentity();
    await oldIdentityFinished;
    await expect(button(shared, "Approve")).toBeVisible();
    await expect(
      shared.getByText("Access could not be verified."),
    ).toHaveCount(0);

    const finishDenial = await holdIdleDenial(shared);
    const refreshedEvidence = shared.waitForResponse(api + "/cases/" + id);
    await button(shared, "Refresh").click();
    await refreshedEvidence;
    await expect(button(shared, "Approve")).toBeVisible();
    await finishDenial();
    await open();
    await expect(button(shared, "Confirm approve")).toBeVisible();
    await shared.keyboard.press("Escape");
    await expect(button(shared, "Approve")).toBeFocused();

    let releaseActiveProposal;
    const activeProposal = new Promise(
      (resolve) => (releaseActiveProposal = resolve),
    );
    await shared.route(
      api + proposalPath,
      async (route) => {
        await activeProposal;
        await route.fulfill({ json: fixture });
      },
      { times: 1 },
    );
    const activeProposalStarted = shared.waitForRequest(api + proposalPath);
    await button(shared, "Refresh").click();
    await activeProposalStarted;
    const evidenceBeforeIdle = caseRequests;
    await shared.clock.fastForward(61000);
    const activeProposalFinished = shared.waitForResponse(api + proposalPath);
    releaseActiveProposal();
    await activeProposalFinished;
    await expect(button(shared, "Approve")).toBeVisible();
    expect(caseRequests).toBe(evidenceBeforeIdle + 1);

    const pollingRun =
      "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
    let pollingRequests = 0;
    let releasePolling;
    const pollingHeld = new Promise(
      (resolve) => (releasePolling = resolve),
    );
    let pollingSecondStarted;
    const pollingSecond = new Promise(
      (resolve) => (pollingSecondStarted = resolve),
    );
    let pollingThirdStarted;
    const pollingThird = new Promise(
      (resolve) => (pollingThirdStarted = resolve),
    );
    await shared.route(api + "/cases/" + id, async (route) => {
      pollingRequests++;
      if (pollingRequests === 2) {
        pollingSecondStarted();
        await pollingHeld;
      }
      if (pollingRequests === 3) pollingThirdStarted();
      await route.fulfill({
        json: {
          id,
          customer_alias: "Synthetic",
          request: "Two charges",
          state: "investigating",
          latest_run_state: "running",
          latest_run_id: pollingRun,
          proposal_id: null,
          blocking_proposal_id: null,
          stale_reason: null,
          decision_reason: null,
          created_at: "2026-12-18T15:00:00Z",
          updated_at: "2026-12-18T15:30:00Z",
          evidence,
          can_investigate: false,
        },
      });
    });
    await shared.route(api + "/runs/" + pollingRun, (route) =>
      route.fulfill({
        json: {
          id: pollingRun,
          state: "running",
          decision: null,
          decision_reason: null,
          error_code: null,
          events: [],
        },
      }),
    );
    await shared.route(api + "/cases/" + id + "/events?*", (route) =>
      route.fulfill({ json: { items: [], next_cursor: null } }),
    );
    await shared.evaluate((caseId) => {
      location.hash = "cases/" + caseId;
    }, id);
    await expect(shared.locator(".investigation")).toBeVisible();
    await shared.clock.fastForward(800);
    await pollingSecond;
    await shared.clock.fastForward(61000);
    releasePolling();
    await shared.clock.fastForward(2000);
    await pollingThird;
    expect(pollingRequests).toBeGreaterThanOrEqual(3);

    denied = 403;
    await shared.clock.fastForward(61000);
    await expect(button(shared, "End original session")).toBeVisible();
    await expect(shared.locator(".evidence,dialog")).toHaveCount(0);
    await shared.reload();
    await expect(
      shared.getByText(/Workspace access denied/),
    ).toBeVisible();
    await expect(button(shared, "Retry")).toBeVisible();
    await expect(button(shared, "Sign in")).toBeVisible();
    await expect(button(shared, "End original session")).toHaveCount(0);
    await shared.close();
  }
});

if (scenario === "separate") {
  test("archived evaluation comparison, development split and recovery", async ({ page }) => {
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    await page.goto(url + "/console/");
    await expect(page.locator(".queue")).toBeVisible();
    await fits(page);
    if (!process.env.CI) {
      await page.screenshot({ path: "preview/queue.png", fullPage: true });
    }
    for (const width of [320, 390, 781, 1051]) {
      await page.setViewportSize({ width, height: 844 });
      await fits(page);
      if (!process.env.CI && width === 390)
        await page.screenshot({ path: "preview/queue-mobile.png", fullPage: true });
    }
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("link", { name: "Evaluations" }).click();
    await expect(page.locator(".score.base")).toContainText("5/20 cases passed");
    await expect(page.locator(".score.tuned")).toContainText("15/20 cases passed");
    await expect(page.getByText("50%", { exact: true })).toHaveCount(2);
    await expect(page.locator(".insight")).toContainText("missed all 5 eligible duplicates");
    await expect(page.getByRole("row", { name: /Blocked proposals/ })).toContainText("14");
    await expect(page.getByRole("row", { name: /New refunds/ }).locator("td")).toHaveText(["0", "0"]);
    const change = page.getByLabel("Outcome change");
    const pairs = page.getByLabel("Paired case", { exact: true });
    await expect(pairs.locator("option")).toHaveCount(20);
    if (!process.env.CI) {
      await page.screenshot({ path: "preview/evaluations.png", fullPage: true });
    }
    for (const width of [320, 360, 780, 781, 860, 861, 1050, 1051, 1440, 390]) {
      await page.setViewportSize({ width, height: 844 });
      await fits(page);
    }
    if (!process.env.CI) {
      await page.screenshot({ path: "preview/evaluations-mobile.png", fullPage: true });
    }
    await change.selectOption("loss");
    await expect(pairs.locator("option")).toHaveCount(5);
    await button(page, "Next case").press("Enter");
    await expect(pairs).toHaveValue("duplicate_by_id-02");
    await expect(button(page, "Next case")).toBeFocused();
    await pairs.selectOption("duplicate_by_id-04");
    await button(page, "Next case").focus();
    await page.keyboard.press("Enter");
    await expect(pairs).toHaveValue("duplicate_by_id-05");
    await expect(pairs).toBeFocused();
    await page.reload();
    await expect(pairs).toHaveValue("duplicate_by_id-05");
    await expect(page.locator(".arm.base")).toContainText("Requested proposal");
    await expect(page.locator(".arm.tuned")).toContainText("No proposal call");
    await change.selectOption("gain");
    await expect(pairs.locator("option")).toHaveCount(15);
    await expect(page.locator(".arm.base")).toContainText("Proposal blocked (409)");
    await page.goBack();
    await expect(pairs).toHaveValue("duplicate_by_id-05");
    await page.goForward();
    await expect(change).toHaveValue("gain");
    await page.getByText("Run details and evidence").click();
    await expect(page.locator(".metadata")).toContainText("Not recorded");
    await fits(page);
    await page.getByRole("link", { name: "Development" }).click();
    await expect(page.locator(".explorer")).toHaveCount(0);
    await expect(page.locator(".score")).toContainText("2/12 cases passed");
    await fits(page);
    await page.getByLabel("Development report").selectOption("prompt");
    await expect(page.locator(".score")).toContainText("0/12 cases passed");
    await page.getByLabel("Development report").selectOption("hosted");
    await expect(page.locator(".score")).toHaveCount(0);
    await page.getByRole("link", { name: "Reproduction instructions" }).click();
    await expect(page.getByRole("heading", { name: "Verify the reports" })).toBeVisible();
    await fits(page);
    await page.route("**/api/v1/evaluations", r => r.fulfill({ status: 503, json: {} }), { times: 1 });
    await page.reload();
    await expect(page.getByRole("alert")).toBeVisible();
    await button(page, "Retry").click();
    await expect(page.locator(".instructions")).toBeVisible();
    await page.getByRole("link", { name: "Matched validation" }).press("Enter");
    await expect(pairs.locator("option")).toHaveCount(20);
    await page.route("**/api/v1/evaluations", route => route.fulfill({ json: {
      version: 1, reports: [{ id: "matched", status: "unverified", model: "Qwen3-4B", scores: [], pairs: [] }],
    } }), { times: 1 });
    await button(page, "Refresh").click();
    await expect(page.getByRole("heading", { name: /failed verification/ })).toBeVisible();
    await expect(page.locator(".score")).toHaveCount(0);
    expect(errors).toEqual([]);
  });

  test("disabled providers and explicit hosted confirmation", async ({ page }) => {
    const api = url + "/api/v1";
    const id = "33333333-3333-4333-8333-333333333333";
    let enabled = false;
    const posts = [];
    await page.route(api + "/console-config", (route) =>
      route.fulfill({ json: { demo: true, default_provider: "openai" } }),
    );
    await page.route(api + "/cases/" + id, (route) =>
      route.fulfill({
        json: {
          id,
          customer_alias: "Synthetic",
          request: "Check two charges",
          state: "open",
          created_at: "2026-12-19T10:00:00Z",
          evidence: [],
          can_investigate: true,
          providers: [
            { name: "mock", label: "Simulation", available: true, model: "scripted-v1" },
            { name: "openai", label: "OpenAI", available: enabled,
              model: enabled ? "synthetic-hosted" : null,
              reason: enabled ? null : "Set OPENAI_API_KEY first." },
          ],
        },
      }),
    );
    await page.route(api + "/cases/" + id + "/events?*", (route) =>
      route.fulfill({ json: { items: [], next_cursor: null } }),
    );
    await page.route(api + "/cases/" + id + "/runs", (route) => {
      posts.push(route.request().postDataJSON());
      return route.fulfill({ status: 503, json: { detail: "Provider unavailable" } });
    });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(url + "/console/#cases/" + id);
    const select = page.getByLabel("Investigation provider");
    const submit = button(page, "Investigate");
    await expect(page.getByRole("alert")).toContainText("OPENAI_API_KEY");
    await expect(submit).toBeDisabled();
    await select.selectOption("mock");
    await expect(submit).toBeEnabled();
    enabled = true;
    await page.reload();
    const consent = page.getByRole("checkbox", { name: /billable OpenAI/ });
    await expect(consent).not.toBeChecked();
    await expect(submit).toBeDisabled();
    await consent.check();
    await select.selectOption("mock");
    await select.selectOption("openai");
    await expect(submit).toBeDisabled();
    await consent.check();
    await fits(page);
    await submit.click();
    await expect(page.getByRole("alert")).toContainText("Provider unavailable");
    await expect(consent).not.toBeChecked();
    await expect(submit).toBeDisabled();
    expect(posts).toEqual([{ provider: "openai" }]);
  });

  test("run attribution is independent of console defaults", async ({ page }) => {
    const api = url + "/api/v1";
    const id = "11111111-1111-4111-8111-111111111111";
    const runId = "22222222-2222-4222-8222-222222222222";
    const stamp = "2026-12-18T15:00:00Z";
    const run = {
      id: runId,
      provider: "local",
      label: "Local model",
      requested_model: "demo-model",
      observed_model: null,
      prompt_version: "prompt-v2",
      initiated_by: "another-analyst",
      state: "failed",
      error_code: "provider_failure",
      provider_calls: [
        { step: 1, finish_reason: "tool_calls", duration_ms: 42, input_tokens: 0, output_tokens: null },
        { step: 2, finish_reason: null, duration_ms: null, input_tokens: null, output_tokens: null },
      ],
      decision: null,
      decision_reason: null,
      events: [],
    };
    await page.route(api + "/cases/" + id, (route) =>
      route.fulfill({
        json: {
          id,
          customer_alias: "Synthetic",
          request: "Two charges",
          state: "open",
          created_at: stamp,
          latest_run_id: runId,
          latest_run_state: run.state,
          evidence: [],
          can_investigate: true,
        },
      }),
    );
    await page.route(api + "/cases/" + id + "/events?*", (route) =>
      route.fulfill({ json: { items: [], next_cursor: null } }),
    );
    await page.route(api + "/runs/" + runId, (route) =>
      route.fulfill({ json: run }),
    );
    await page.goto(url + "/console/#cases/" + id);
    await expect(page.locator(".meta")).toContainText("Default provider · mock");
    const panel = page.locator(".investigation");
    await expect(panel).toContainText("Local model");
    await expect(panel).toContainText("Provider failure");
    await panel.getByText("Model calls (2)").click();
    await expect(panel.getByText(/Input tokens 0/)).toContainText("Output tokens unknown");
    await expect(panel.getByText(/Response unconfirmed/)).toBeVisible();
    await expect(panel).not.toContainText("scripted");
    await expectRunSource(
      panel, "demo-model", "Not reported", "prompt-v2", "another-analyst",
    );
    run.observed_model = "m".repeat(50);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.reload();
    await expectRunSource(
      panel, "demo-model", run.observed_model, "prompt-v2", "another-analyst",
    );
    run.requested_revision = "sha256:" + "a".repeat(64);
    await page.reload();
    await expect(panel.getByText(run.requested_revision)).toBeVisible();
    await fits(page);
    run.observed_model = null;
    run.state = "completed";
    run.error_code = null;
    run.decision = "clarify";
    run.decision_reason = "missing_evidence";
    await page.reload();
    await expect(panel).toContainText("Missing evidence");
    await expect(panel.getByText("Not reported", { exact: true })).toBeVisible();
    await expect(panel).not.toContainText("Provider failure");
    run.decision_reason = "possible_duplicate";
    await page.reload();
    await expect(panel).toContainText("Review the captures and investigate again");
    await expect(button(page, "Approve")).toHaveCount(0);
    await fits(page);
  });
}
