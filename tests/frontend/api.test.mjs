import assert from "node:assert/strict";
import { test } from "node:test";

import { ApiError, apiRequest } from "../../app/static/api.mjs";

test("GET reads fresh JSON and cancels its completed timeout", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ items: [] }));
  assert.deepEqual(await apiRequest("/api/requests"), { items: [] });
  const [path, options] = fetch.mock.calls[0].arguments;
  assert.equal(path, "/api/requests");
  assert.equal(options.method, "GET");
  assert.equal(options.cache, "no-store");
  assert.equal(options.body, undefined);
  t.mock.timers.tick(10_000);
  assert.equal(options.signal.aborted, false);
});

test("POST serializes the submission and sends it once", async (t) => {
  const body = { student_name: "Taylor Example", description: "Help with a loop." };
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ id: 7 }, { status: 201 }));
  assert.deepEqual(await apiRequest("/api/requests", { method: "POST", body }), { id: 7 });
  assert.equal(fetch.mock.callCount(), 1);
  const [, options] = fetch.mock.calls[0].arguments;
  assert.equal(options.method, "POST");
  assert.equal(options.headers["Content-Type"], "application/json");
  assert.deepEqual(JSON.parse(options.body), body);
});

test("validation errors retain field details for the submission form", async (t) => {
  const details = [{ loc: ["body", "description"], msg: "String should have at least 1 character", type: "string_too_short" }];
  t.mock.method(globalThis, "fetch", async () => Response.json({ detail: details }, { status: 422 }));
  await assert.rejects(apiRequest("/api/requests", { method: "POST", body: {} }), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 422);
    assert.deepEqual(error.details, details);
    return true;
  });
});

test("a conflicting TA action keeps the server's explanation", async (t) => {
  const message = "The request's state or assigned TA does not allow this action.";
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ detail: message }, { status: 409 }));
  await assert.rejects(apiRequest("/api/requests/7/claim", { method: "POST", body: { ta_name: "Alex Example" } }),
    (error) => error instanceof ApiError && error.status === 409 && error.message === message);
  assert.equal(fetch.mock.callCount(), 1);
});

test("an HTML server-error page is reported as an unavailable server", async (t) => {
  t.mock.method(globalThis, "fetch", async () => new Response("<h1>Service unavailable</h1>", { status: 503 }));
  await assert.rejects(apiRequest("/api/requests", { method: "POST", body: {} }), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 503);
    assert.match(error.message, /server is unavailable/i);
    assert.doesNotMatch(error.message, /check the request details|<h1>/i);
    return true;
  });
});

test("an unreadable success response leaves a POST unconfirmed without retrying it", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response("not JSON", { status: 200 }));
  await assert.rejects(apiRequest("/api/requests", { method: "POST", body: {} }),
    (error) => error instanceof ApiError && error.status === 0);
  assert.equal(fetch.mock.callCount(), 1);
});

test("a lost POST connection is not automatically retried", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async () => { throw new TypeError("private network details"); });
  await assert.rejects(apiRequest("/api/requests", { method: "POST", body: {} }), (error) => {
    assert.ok(error instanceof ApiError);
    assert.equal(error.status, 0);
    assert.doesNotMatch(error.message, /private network details/);
    return true;
  });
  assert.equal(fetch.mock.callCount(), 1);
});

function waitForAbort(signal) {
  return new Promise((resolve, reject) => {
    signal.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
  });
}

test("a stalled POST is aborted after ten seconds and sent only once", async (t) => {
  // Advance the clock instead of making the test spend ten real seconds waiting.
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const fetch = t.mock.method(globalThis, "fetch", (path, options) => waitForAbort(options.signal));
  const request = apiRequest("/api/requests", { method: "POST", body: {} });
  const failed = assert.rejects(request, (error) => error instanceof ApiError && error.status === 0);
  const signal = fetch.mock.calls[0].arguments[1].signal;
  t.mock.timers.tick(9_999);
  assert.equal(signal.aborted, false);
  t.mock.timers.tick(1);
  await failed;
  assert.equal(signal.aborted, true);
  assert.equal(fetch.mock.callCount(), 1);
});

test("the deadline also covers a response body that never finishes", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let readingStarted = false;
  const fetch = t.mock.method(globalThis, "fetch", (path, options) => ({
    ok: true, status: 200,
    json() { readingStarted = true; return waitForAbort(options.signal); },
  }));
  const request = apiRequest("/api/requests", { method: "POST", body: {} });
  const failed = assert.rejects(request, (error) => error instanceof ApiError && error.status === 0);
  await Promise.resolve();
  assert.equal(readingStarted, true);
  t.mock.timers.tick(10_000);
  await failed;
  assert.equal(fetch.mock.callCount(), 1);
});
