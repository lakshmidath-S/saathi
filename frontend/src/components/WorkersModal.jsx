import React, { useEffect, useState } from "react";

export default function WorkersModal({ workers, open, onClose, onSaveWorker, onPingAll }) {
  const [drafts, setDrafts] = useState({});
  const [savedId, setSavedId] = useState(null);
  const [pinging, setPinging] = useState(false);

  useEffect(() => {
    if (open) {
      setDrafts({});
      setSavedId(null);
    }
  }, [open]);

  if (!open) return null;

  const getDraft = (w) => drafts[w.id] || { host_url: w.host_url, model: w.model, enabled: w.enabled };

  const isDirty = (w) => {
    const d = getDraft(w);
    return d.host_url !== w.host_url || d.model !== w.model || d.enabled !== w.enabled;
  };

  const setField = (id, field, value, base) => {
    setSavedId(null);
    setDrafts((prev) => ({
      ...prev,
      [id]: { ...(prev[id] || { host_url: base.host_url, model: base.model, enabled: base.enabled }), [field]: value },
    }));
  };

  const handleSave = async (w) => {
    await onSaveWorker(w.id, getDraft(w));
    setDrafts((prev) => {
      const next = { ...prev };
      delete next[w.id];
      return next;
    });
    setSavedId(w.id);
  };

  const handlePing = async () => {
    setPinging(true);
    try {
      for (const w of workers) {
        if (isDirty(w)) {
          await onSaveWorker(w.id, getDraft(w));
        }
      }
      setDrafts({});
      await onPingAll();
    } finally {
      setPinging(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <div className="w-full max-w-2xl rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3.5">
          <div>
            <h2 className="text-sm font-semibold text-white">
              Worker Cluster (1 Controller + 2 Model Machines)
            </h2>
            <p className="text-xs text-slate-400">
              This machine handles UI, Vault, Policy &amp; Browser. Point each AI role to its dedicated LAN Ollama endpoint.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-md border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
          >
            Close
          </button>
        </div>

        <div className="space-y-3 p-5">
          {workers.map((w) => {
            const d = getDraft(w);
            const dirty = isDirty(w);
            return (
              <div
                key={w.id}
                className="rounded-lg border border-slate-800 bg-slate-950/80 p-3.5 text-xs"
              >
                <div className="mb-2 flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <span className="font-semibold text-white">{w.name}</span>
                    <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-indigo-300">
                      {w.role}
                    </span>
                    {dirty && (
                      <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                        Unsaved
                      </span>
                    )}
                    {!dirty && savedId === w.id && (
                      <span className="rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                        Saved
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`text-[11px] font-medium ${
                        w.status === "online"
                          ? "text-emerald-400"
                          : w.status === "offline"
                          ? "text-rose-400"
                          : "text-slate-400"
                      }`}
                    >
                      {w.status}
                      {w.latency_ms !== null ? ` (${w.latency_ms}ms)` : ""}
                    </span>
                    <label className="flex items-center gap-1 text-[11px] text-slate-300">
                      <input
                        type="checkbox"
                        checked={d.enabled}
                        onChange={(e) => setField(w.id, "enabled", e.target.checked, w)}
                      />
                      Enabled
                    </label>
                  </div>
                </div>

                <div className="grid gap-2 sm:grid-cols-3">
                  <input
                    type="text"
                    value={d.host_url}
                    onChange={(e) => setField(w.id, "host_url", e.target.value, w)}
                    placeholder="http://192.168.1.x:11434"
                    className="sm:col-span-2 rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-white"
                  />
                  <div className="flex gap-1.5">
                    <input
                      type="text"
                      value={d.model}
                      onChange={(e) => setField(w.id, "model", e.target.value, w)}
                      placeholder="model tag"
                      className="w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-white"
                    />
                    <button
                      type="button"
                      onClick={() => handleSave(w)}
                      className="rounded bg-indigo-600 px-2.5 py-1.5 font-semibold text-white hover:bg-indigo-500"
                    >
                      Save
                    </button>
                  </div>
                </div>
                {w.last_error && (
                  <p className="mt-1.5 truncate text-[11px] text-rose-400">{w.last_error}</p>
                )}
              </div>
            );
          })}
        </div>

        <div className="flex justify-end gap-2 border-t border-slate-800 px-5 py-3">
          <button
            type="button"
            disabled={pinging}
            onClick={handlePing}
            className="rounded-lg bg-slate-800 px-4 py-1.5 text-xs font-semibold text-white hover:bg-slate-700"
          >
            {pinging ? "Saving & Pinging..." : "Save & Ping Workers"}
          </button>
        </div>
      </div>
    </div>
  );
}
