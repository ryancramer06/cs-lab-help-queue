import assert from "node:assert/strict";
import { setImmediate } from "node:timers/promises";
import { test } from "node:test";

function studentPage(t, { trackedId = null } = {}) {
  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) {
      const listeners = new Map();
      elements.set(id, {
        textContent: "", value: "", resetCount: 0,
        classList: { add() {}, remove() {}, contains() { return false; } },
        addEventListener: (type, listener) => listeners.set(type, listener),
        submit: () => listeners.get("submit")({ preventDefault() {} }),
        querySelectorAll: () => [],
        reportValidity: () => true,
        replaceChildren(...children) { this.textContent = children.map((child) => child.textContent).join(""); },
        reset() { this.resetCount += 1; },
        setAttribute() {},
      });
    }
    return elements.get(id);
  }
  const install = (key, value) => {
    const previous = Object.getOwnPropertyDescriptor(globalThis, key);
    Object.defineProperty(globalThis, key, { configurable: true, value });
    t.after(() => {
      if (previous) Object.defineProperty(globalThis, key, previous);
      else delete globalThis[key];
    });
  };
  install("document", {
    hidden: false, getElementById: element, createElement: () => ({}), addEventListener() {},
  });
  install("window", { addEventListener() {} });
  install("sessionStorage", { getItem: () => trackedId, setItem() {} });
  t.mock.timers.enable({ apis: ["setTimeout"] });
  return element;
}

function trackingResponse(id) {
  return Response.json({
    request: { id, student_name: "Taylor Example", assignment: "Lab 4", status: "pending", created_at: "2026-01-01T00:00:00Z" },
    position: 2,
  });
}

function readResponse(path) {
  if (path === "/api/config") return Response.json({ demo_mode: false });
  if (path.startsWith("/api/requests?")) return Response.json({ items: [], total: 0 });
  throw new Error(`Unexpected request: ${path}`);
}

test("manual tracking takes priority over a slow refresh and deduplicates the same ID", async (t) => {
  const element = studentPage(t, { trackedId: "7" });
  const previous = Promise.withResolvers();
  const next = Promise.withResolvers();
  const fetch = t.mock.method(globalThis, "fetch", async (path) => {
    if (path === "/api/requests/7/tracking") return previous.promise;
    if (path === "/api/requests/12/tracking") return next.promise;
    return readResponse(path);
  });
  await import("../../app/static/student.mjs?manual-tracking");
  element("request-id").value = "12";
  element("track-form").submit();
  element("track-form").submit();
  assert.deepEqual(fetch.mock.calls.map(({ arguments: [path] }) => path).filter((path) => path.endsWith("/tracking")), [
    "/api/requests/7/tracking", "/api/requests/12/tracking",
  ]);

  next.resolve(trackingResponse(12));
  await setImmediate();
  assert.match(element("tracked-summary").textContent, /#12$/);

  previous.resolve(trackingResponse(7));
  await setImmediate();
  assert.match(element("tracked-summary").textContent, /#12$/);
});

test("a gateway error keeps the submission and tells the student to check the queue", async (t) => {
  const element = studentPage(t);
  t.mock.method(globalThis, "FormData", function () { return [["student_name", "Taylor Example"]]; });
  const fetch = t.mock.method(globalThis, "fetch", async (path, options) => options.method === "POST" ?
    new Response("Gateway timeout", { status: 504 }) : readResponse(path));
  await import("../../app/static/student.mjs?gateway-error");
  await setImmediate();
  await element("request-form").submit();

  assert.match(element("form-message").textContent, /couldn’t confirm.*check the queue/i);
  assert.equal(element("request-form").resetCount, 0);
  assert.equal(element("request-fields").disabled, false);
  assert.equal(fetch.mock.calls.filter(({ arguments: [, options] }) => options.method === "POST").length, 1);
});
