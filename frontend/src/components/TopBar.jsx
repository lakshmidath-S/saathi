import React from "react";

const STATUS_BADGE = {
  idle: "bg-slate-800 text-slate-300 border-slate-700",
  running: "bg-sky-500/15 text-sky-300 border-sky-500/40",
  awaiting_handoff: "bg-amber-500/15 text-amber-300 border-amber-500/40",
  stopped: "bg-rose-500/15 text-rose-300 border-rose-500/40",
  completed: "bg-emerald-500/15 text-emerald-300 border-emerald-500/40",
  failed: "bg-rose-500/15 text-rose-300 border-rose-500/40",
};

const WORKER_DOT = {
  online: "bg-emerald-400",
  offline: "bg-rose-400",
  busy: "bg-amber-400",
  unknown: "bg-slate-500",
};

export default function TopBar({
  task,
  workers,
  mode,
  onModeChange,
  onOpenWorkers,
  onMasterStop,
  stopping,
}) {
  const status = task?.status || "idle";
  const canStop = status === "running" || status === "awaiting_handoff";

  return (
    <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-slate-900/90 px-4 py-2.5">
      <div className="flex items-center gap-3">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 font-bold text-white shadow-sm">
          S
        </div>
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-sm font-semibold tracking-tight text-white">
              SAATHI
            </h1>
            <span
              className={`rounded-full border px-2 py-0.5 text-[11px] font-medium uppercase tracking-wide ${
                STATUS_BADGE[status] || STATUS_BADGE.idle
              }`}
            >
              {status.replace("_", " ")}
            </span>
          </div>
          <p className="text-xs text-slate-400">
            Privacy-first administrative assistant · 1 machine per model (3 workers)
          </p>
        </div>
      </div>

      {/* 3-Machine Cluster Status Strip */}
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={onOpenWorkers}
          className="flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-950/70 px-2.5 py-1.5 text-xs text-slate-200 hover:border-slate-500"
          title="Configure 3-machine endpoints"
        >
          {workers.map((w) => {
            const isActive = task?.active_worker === w.role;
            return (
              <span
                key={w.id}
                className={`flex items-center gap-1.5 rounded px-1.5 py-0.5 ${
                  isActive ? "bg-indigo-500/20 text-indigo-200 ring-1 ring-indigo-400/50" : ""
                }`}
              >
                <span
                  className={`h-2 w-2 rounded-full ${
                    isActive ? "animate-pulse bg-indigo-400" : WORKER_DOT[w.status] || WORKER_DOT.unknown
                  }`}
                />
                <span className="font-medium capitalize">{w.role}</span>
              </span>
            );
          })}
          <span className="ml-1 text-[11px] text-slate-400">Configure</span>
        </button>

        {/* Execution Mode Switch */}
        <div className="flex rounded-lg border border-slate-700 bg-slate-950 p-0.5 text-xs">
          <button
            type="button"
            onClick={() => onModeChange("workers")}
            disabled={canStop}
            className={`rounded-md px-2.5 py-1 font-medium transition ${
              mode === "workers"
                ? "bg-indigo-600 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            3-Machine Ollama
          </button>
          <button
            type="button"
            onClick={() => onModeChange("ui_demo")}
            disabled={canStop}
            className={`rounded-md px-2.5 py-1 font-medium transition ${
              mode === "ui_demo"
                ? "bg-amber-600 text-white"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            Guided practice
          </button>
        </div>

        {/* Master Control Stop Button */}
        <button
          type="button"
          disabled={!canStop || stopping}
          onClick={onMasterStop}
          className={`flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-bold uppercase tracking-wider shadow transition ${
            canStop
              ? "bg-rose-600 text-white hover:bg-rose-500 ring-2 ring-rose-500/40"
              : "cursor-not-allowed border border-slate-800 bg-slate-900 text-slate-500"
          }`}
        >
          <span className="h-2.5 w-2.5 rounded-sm bg-current" />
          {stopping ? "Stopping..." : "Master Stop"}
        </button>
      </div>
    </header>
  );
}
