import assert from "node:assert/strict";
import test from "node:test";
import { loadAppMode } from "../../app/static/ui.mjs";

function modeNotice(t) {
  const notice = { hidden: true, className: "", textContent: "" };
  const original = Object.getOwnPropertyDescriptor(globalThis, "document");
  Object.defineProperty(globalThis, "document", {
    configurable: true,
    value: { getElementById: () => notice },
  });
  t.after(() => {
    if (original) Object.defineProperty(globalThis, "document", original);
    else delete globalThis.document;
  });
  return notice;
}

test("demo mode identifies fictional data and does not enable writes", async (t) => {
  const notice = modeNotice(t);
  t.mock.method(globalThis, "fetch", async () => Response.json({ demo_mode: true }));
  assert.equal(await loadAppMode(), "demo");
  assert.equal(notice.hidden, false);
  assert.match(notice.textContent, /read-only demo.*fictional/i);
});

test("interactive mode is enabled only after an explicit server response", async (t) => {
  const notice = modeNotice(t);
  t.mock.method(globalThis, "fetch", async () => Response.json({ demo_mode: false }));
  assert.equal(await loadAppMode(), "interactive");
  assert.equal(notice.hidden, true);
});

for (const [name, response] of [
  ["a failed mode lookup", () => Response.json({ detail: "unavailable" }, { status: 503 })],
  ["a string instead of a boolean", () => Response.json({ demo_mode: "false" })],
  ["a missing mode", () => Response.json({})],
]) {
  test(`${name} leaves writes unavailable`, async (t) => {
    const notice = modeNotice(t);
    t.mock.method(globalThis, "fetch", async () => response());
    assert.equal(await loadAppMode(), "unavailable");
    assert.equal(notice.hidden, false);
    assert.match(notice.textContent, /couldn’t verify/i);
  });
}
