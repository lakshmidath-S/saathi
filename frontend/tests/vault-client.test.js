import assert from "node:assert/strict";
import test from "node:test";
import { api, vaultSessionChanged } from "../src/api.js";

test("uploadVaultBatchFile sends raw binary body with file Content-Type instead of application/json", async (t) => {
  const calls = [];
  const prevFetch = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options });
    return new Response(JSON.stringify({ doc_id: "doc_1", status: "ready" }), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  t.after(() => {
    globalThis.fetch = prevFetch;
  });

  const blob = new Blob([new Uint8Array([1, 2, 3])], { type: "image/png" });
  const res = await api.uploadVaultBatchFile("batch_1", "doc_1", blob);
  assert.equal(res.status, "ready");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].options.method, "PUT");
  assert.equal(calls[0].options.headers["Content-Type"], "image/png");
  assert.equal(calls[0].options.body, blob);
});

test("structured API error preserves code and currentRevision", async (t) => {
  const prevFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response(
      JSON.stringify({
        code: "stale_revision",
        detail: "Profile changed",
        current_revision: 4,
      }),
      { status: 409, headers: { "Content-Type": "application/json" } },
    );
  t.after(() => {
    globalThis.fetch = prevFetch;
  });

  await assert.rejects(
    () => api.updateVaultField("full_name", "TEST", 3),
    (err) => err.status === 409 && err.code === "stale_revision" && err.currentRevision === 4,
  );
});

test("vaultSessionChanged detects controller restart", () => {
  assert.equal(vaultSessionChanged(null, { session_id: "a" }), false);
  assert.equal(vaultSessionChanged({ session_id: "a" }, { session_id: "a" }), false);
  assert.equal(vaultSessionChanged({ session_id: "a" }, { session_id: "b" }), true);
});
