const API_BASE = "";

async function request(path, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    const detail = await res.text();
    throw new Error(detail || `HTTP ${res.status}`);
  }
  return res.json();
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
  stopTask: (taskId) =>
    request(`/api/tasks/${taskId}/stop`, { method: "POST" }),
};

export function connectTaskSocket(taskId, onState) {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const ws = new WebSocket(`${proto}//${window.location.host}/ws/tasks/${taskId}`);
  ws.onmessage = (evt) => {
    try {
      onState(JSON.parse(evt.data));
    } catch {
      // ignore malformed frames
    }
  };
  return ws;
}
