const API_BASE = "";

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const body = await res.text();
    let detail = body;
    try {
      const payload = JSON.parse(body);
      if (typeof payload.detail === "string") detail = payload.detail;
    } catch {
      // A proxy may return plain text.
    }
    const error = new Error(detail || `HTTP ${res.status}`);
    error.status = res.status;
    throw error;
  }
  return res.status === 204 ? null : res.json();
}

export const api = {
  getPortals: () => request("/api/portals"),
  getWorkers: (ping = false) => request(`/api/workers?ping=${ping}`),
  pingWorkers: () => request("/api/workers/ping", { method: "POST" }),
  updateWorker: (id, body) =>
    request(`/api/workers/${id}`, { method: "PUT", body: JSON.stringify(body) }),
  getVault: (reveal = false) => request(`/api/vault?reveal=${reveal}`),
  updateVaultField: (key, value) =>
    request(`/api/vault/fields/${encodeURIComponent(key)}`, {
      method: "PUT",
      body: JSON.stringify({ value }),
    }),
  getActiveTask: () => request("/api/tasks/active"),
  getTask: (taskId, signal) => request(`/api/tasks/${taskId}`, { signal }),
  startTask: (goal, start_url, mode) =>
    request("/api/tasks", {
      method: "POST",
      body: JSON.stringify({ goal, start_url, mode }),
    }),
  sendMessage: (taskId, text) =>
    request(`/api/tasks/${taskId}/messages`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
  submitHandoff: (taskId, reply) =>
    request(`/api/tasks/${taskId}/handoff`, {
      method: "POST",
      body: JSON.stringify(reply),
    }),
  sendTaskInput: (taskId, input, signal) =>
    request(`/api/tasks/${taskId}/input`, {
      method: "POST", body: JSON.stringify(input), signal,
    }),
  stopTask: (taskId) =>
    request(`/api/tasks/${taskId}/stop`, { method: "POST" }),
};

export function newerTaskSnapshot(current, snapshot) {
  if (current?.id !== snapshot.id || current.revision >= snapshot.revision) return current;
  return snapshot;
}

export function taskIsActive(task) {
  return task?.status === "running" || task?.status === "awaiting_handoff";
}

export function connectTaskSocket(taskId, onState, onReconnecting, onMissing) {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${proto}//${window.location.host}/ws/tasks/${taskId}`;
  let ws, timer, resync;
  let closed = false;
  let retryMs = 1000;

  function close() {
    closed = true;
    clearTimeout(timer);
    resync?.abort();
    ws?.close();
  }

  function publish(snapshot) {
    if (closed || snapshot?.id !== taskId) return;
    onState(snapshot);
    if (!taskIsActive(snapshot)) close();
  }

  function connect() {
    ws = new WebSocket(url);
    ws.onmessage = (event) => {
      if (closed) return;
      let snapshot;
      try {
        snapshot = JSON.parse(event.data);
      } catch {
        ws.close();
        return;
      }
      retryMs = 1000;
      onReconnecting(false);
      publish(snapshot);
    };
    ws.onclose = () => {
      if (closed) return;
      onReconnecting(true);
      // The task may have finished while the socket was down.
      resync?.abort();
      resync = new AbortController();
      api.getTask(taskId, resync.signal).then(publish).catch((error) => {
        if (!closed && error.status === 404) {
          close();
          onMissing();
        }
      });
      timer = setTimeout(connect, retryMs);
      retryMs = Math.min(retryMs * 2, 10000);
    };
  }

  connect();
  return { close };
}
