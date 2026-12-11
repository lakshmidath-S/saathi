const API_BASE = "";

async function parseErrorResponse(res) {
  const body = await res.text();
  let detail = body;
  let code = null;
  let currentRevision = null;
  try {
    const payload = JSON.parse(body);
    if (typeof payload.detail === "string") detail = payload.detail;
    if (typeof payload.code === "string") code = payload.code;
    if (typeof payload.current_revision === "number") currentRevision = payload.current_revision;
  } catch {
    // A proxy may return plain text.
  }
  const error = new Error(detail || `HTTP ${res.status}`);
  error.status = res.status;
  error.code = code;
  error.currentRevision = currentRevision;
  return error;
}

async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const isBinaryBody =
    typeof Blob !== "undefined" && options.body instanceof Blob ||
    options.body instanceof ArrayBuffer ||
    ArrayBuffer.isView(options.body) ||
    (typeof FormData !== "undefined" && options.body instanceof FormData);

  if (!isBinaryBody && options.body !== undefined && !("Content-Type" in headers) && !("content-type" in headers)) {
    headers["Content-Type"] = "application/json";
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });
  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  return res.json();
}

export const api = {
  getPortals: () => request("/api/portals"),
  getWorkers: (ping = false) => request(`/api/workers?ping=${ping}`),
  pingWorkers: () => request("/api/workers/ping", { method: "POST" }),
  updateWorker: (id, body) =>
    request(`/api/workers/${id}`, { method: "PUT", body: JSON.stringify(body) }),

  getVault: (signal) => request("/api/vault", { signal }),
  retryVault: () => request("/api/vault/retry", { method: "POST" }),
  getVaultField: (key, signal) =>
    request(`/api/vault/fields/${encodeURIComponent(key)}`, { signal }),
  updateVaultField: (key, value, expectedRevision, clear = false) =>
    request(`/api/vault/fields/${encodeURIComponent(key)}`, {
      method: "PUT",
      body: JSON.stringify({ value, expected_revision: expectedRevision, clear }),
    }),

  createVaultBatch: (files) =>
    request("/api/vault/batches", {
      method: "POST",
      body: JSON.stringify({ files }),
    }),
  uploadVaultBatchFile: (batchId, fileId, file, signal) =>
    request(`/api/vault/batches/${encodeURIComponent(batchId)}/files/${encodeURIComponent(fileId)}`, {
      method: "PUT",
      headers: { "Content-Type": file.type || "application/octet-stream" },
      body: file,
      signal,
    }),
  extractVaultBatch: (batchId, retryFailedOnly = true) =>
    request(`/api/vault/batches/${encodeURIComponent(batchId)}/extract`, {
      method: "POST",
      body: JSON.stringify({ retry_failed_only: retryFailedOnly }),
    }),
  getVaultBatch: (batchId, signal) =>
    request(`/api/vault/batches/${encodeURIComponent(batchId)}`, { signal }),
  confirmVaultBatch: (batchId, payload) =>
    request(`/api/vault/batches/${encodeURIComponent(batchId)}/confirm`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  cancelVaultBatch: (batchId) =>
    request(`/api/vault/batches/${encodeURIComponent(batchId)}`, { method: "DELETE" }),
  deleteVaultDocument: (docId) =>
    request(`/api/vault/documents/${encodeURIComponent(docId)}`, { method: "DELETE" }),
  setDocumentRole: (docId, docRole) =>
    request(`/api/vault/documents/${encodeURIComponent(docId)}/role`, {
      method: "PUT",
      body: JSON.stringify({ doc_role: docRole }),
    }),
  fetchPagePreviewBlob: async (docId, pageNumber, signal) => {
    const res = await fetch(
      `${API_BASE}/api/vault/documents/${encodeURIComponent(docId)}/pages/${encodeURIComponent(pageNumber)}`,
      { headers: { Accept: "image/png" }, signal },
    );
    if (!res.ok) {
      throw await parseErrorResponse(res);
    }
    return res.blob();
  },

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
  stopTask: (taskId) =>
    request(`/api/tasks/${taskId}/stop`, { method: "POST" }),
};

export function vaultSessionChanged(previousVault, nextVault) {
  return Boolean(previousVault?.session_id && nextVault?.session_id && previousVault.session_id !== nextVault.session_id);
}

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
