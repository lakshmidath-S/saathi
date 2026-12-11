import assert from "node:assert/strict";
import test from "node:test";
import { setImmediate } from "node:timers/promises";
import { api, connectTaskSocket, newerTaskSnapshot } from "../src/api.js";

test("late REST and socket responses preserve the latest task state", () => {
  const completed = { id: "first", revision: 9, status: "completed" };
  const earlier = { id: "first", revision: 8, status: "running" };
  assert.equal(newerTaskSnapshot(earlier, completed), completed);
  assert.equal(newerTaskSnapshot(completed, earlier), completed);
  const next = { id: "second", revision: 1, status: "running" };
  assert.equal(newerTaskSnapshot(next, completed), next);
});

test("a disconnect picks up completion through REST and ends the subscription", async (t) => {
  const sockets = [];
  class Socket {
    constructor() { sockets.push(this); }
    close() { this.closed = true; }
  }
  const previousWindow = globalThis.window;
  const previousSocket = globalThis.WebSocket;
  globalThis.window = { location: { protocol: "http:", host: "localhost" } };
  globalThis.WebSocket = Socket;
  t.after(() => {
    globalThis.window = previousWindow;
    globalThis.WebSocket = previousSocket;
  });

  const completed = { id: "first", revision: 9, status: "completed" };
  const getTask = t.mock.method(api, "getTask", async () => completed);
  const updates = [];
  const stream = connectTaskSocket("first", (state) => updates.push(state), () => {}, assert.fail);
  t.after(() => stream.close());

  sockets[0].onclose();
  await setImmediate();
  assert.deepEqual(updates, [completed]);
  assert.equal(sockets[0].closed, true);
  sockets[0].onclose();
  assert.equal(getTask.mock.callCount(), 1);
});

test("optional additive completion field in TaskState does not break snapshot ordering (U-08)", () => {
  const earlier = { id: "t1", revision: 2, status: "running" };
  const withCompletion = {
    id: "t1",
    revision: 3,
    status: "completed",
    completion: {
      agent_done: true,
      agent_success: true,
      judge: true,
      verifier: null,
      verifier_name: null,
      verified: false,
      verdict: "completed",
      reason: "Completed (unverified)",
    },
  };
  assert.equal(newerTaskSnapshot(earlier, withCompletion), withCompletion);
  assert.equal(newerTaskSnapshot(withCompletion, earlier), withCompletion);
});
