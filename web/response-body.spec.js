import { expect, test } from "@playwright/test";
import {
  Failure,
  StaleIdentity,
  StaleRequest,
  identity,
  invalidateRequests,
  request,
  requestGeneration,
} from "./api.ts";

// A route that delays fetch itself misses the race after headers arrive.
// With no buffering, pull runs only once the client starts reading JSON.
function delayedBody(status) {
  const reading = Promise.withResolvers();
  const body = new ReadableStream(
    { pull: (controller) => reading.resolve(controller) },
    { highWaterMark: 0 },
  );
  return { response: new Response(body, { status }), reading: reading.promise };
}

function finish(controller, text) {
  if (text === undefined) {
    controller.error(new Error("Interrupted response"));
  } else {
    controller.enqueue(new TextEncoder().encode(text));
    controller.close();
  }
}

test.describe("response ownership", () => {
  // The database harness invokes Playwright once per scenario. Run these
  // independent client tests once, or directly with no scenario selected.
  if (process.env.SCENARIO && process.env.SCENARIO !== "duplicate") return;

  const originalFetch = globalThis.fetch;
  const user = {
    actor_id: "current",
    workspace: "demo",
    role: "reviewer",
    csrf_token: "synthetic",
  };
  let expired;
  test.beforeEach(async () => {
    expired = [];
    globalThis.window = new EventTarget();
    window.addEventListener("expired", (event) => expired.push(event.detail));
    globalThis.fetch = async (path) =>
      Response.json(path.endsWith("/console-config") ? { demo: false } : user);
    await identity();
  });

  test.afterEach(() => {
    globalThis.fetch = originalFetch;
    delete globalThis.window;
  });

  for (const [label, status, text] of [
    ["previous account", 200, JSON.stringify({ ...user, actor_id: "previous" })],
    ["expired", 401, "{}"],
    ["revoked", 403, '{"reason":"membership_required"}'],
    ["outage", 503, '{"detail":"Unavailable"}'],
    ["malformed success", 200, "{"],
    ["interrupted success", 200, undefined],
    ["malformed denial", 401, "{"],
    ["interrupted denial", 403, undefined],
  ]) {
    test(`superseded identity ignores ${label}`, async () => {
      const owner = requestGeneration();
      const { response, reading } = delayedBody(status);
      globalThis.fetch = async () => response;
      const older = request("/me");
      const controller = await reading;
      globalThis.fetch = async () => Response.json(user);
      expect(await request("/me")).toEqual(user);
      finish(controller, text);
      await expect(older).rejects.toBeInstanceOf(StaleIdentity);
      expect(expired).toEqual([]);
      expect(requestGeneration()).toBe(owner);

      globalThis.fetch = async (_, { headers }) => {
        expect(headers["X-CSRF-Token"]).toBe(user.csrf_token);
        return new Response(null, { status: 204 });
      };
      await request("/auth/logout", {});
    });
  }

  for (const status of [401, 403]) {
    test(`current ${status} still conceals access with unreadable JSON`, async () => {
      const { response, reading } = delayedBody(status);
      globalThis.fetch = async () => response;
      const current = request("/me");
      finish(await reading, status === 401 ? "{" : undefined);
      await expect(current).rejects.toBeInstanceOf(Failure);
      expect(expired).toEqual([status]);
    });
  }

  test("a current malformed success fails without exposing body contents", async () => {
    const { response, reading } = delayedBody(200);
    globalThis.fetch = async () => response;
    const current = request("/me");
    finish(await reading, "invalid synthetic payload");
    await expect(current).rejects.toThrow(
      /^Could not read the response\. Refresh and retry\.$/,
    );
    expect(expired).toEqual([]);
  });

  for (const status of [200, 401]) {
    test(`screen cancellation while reading ${status} discards the result`, async () => {
      const { response, reading } = delayedBody(status);
      globalThis.fetch = async () => response;
      const screen = new AbortController();
      const older = request(
        "/cases",
        undefined,
        undefined,
        undefined,
        undefined,
        screen.signal,
      );
      const controller = await reading;
      screen.abort();
      finish(controller, "{}");
      await expect(older).rejects.toBeInstanceOf(StaleRequest);
      expect(expired).toEqual([]);
    });
  }

  test("a session change discards an in-progress data body", async () => {
    const { response, reading } = delayedBody(200);
    globalThis.fetch = async () => response;
    const older = request("/cases");
    const controller = await reading;
    invalidateRequests();
    finish(controller, "[]");
    await expect(older).rejects.toBeInstanceOf(StaleRequest);
  });

  test("a same-session check leaves active data readable", async () => {
    const { response, reading } = delayedBody(200);
    globalThis.fetch = async () => response;
    const active = request("/cases");
    const controller = await reading;
    globalThis.fetch = async () => Response.json(user);
    await request("/me");
    finish(controller, '[{"id":"current-case"}]');
    expect(await active).toEqual([{ id: "current-case" }]);
  });
});
