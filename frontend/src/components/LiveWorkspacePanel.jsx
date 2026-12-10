import React, { useEffect, useState } from "react";
import PortalView from "./PortalView";
import TaskViewport from "./TaskViewport";

export default function LiveWorkspacePanel({
  task,
  startUrl,
  choice,
  vault,
  revealVault,
  onToggleRevealVault,
  onUpdateVaultField,
  inputEnabled,
  onInputPendingChange,
}) {
  const [activeTab, setActiveTab] = useState("portal");
  useEffect(() => { setActiveTab("portal"); }, [choice]);
  useEffect(() => {
    if (task?.id) setActiveTab("browser");
  }, [task?.id, task?.pending_handoff?.id]);
  const [editingKey, setEditingKey] = useState(null);
  const [editValue, setEditValue] = useState("");

  const elements = task?.dom_elements || [];
  const logs = task?.step_logs || [];
  const plan = task?.plan || [];
  const planStep = task?.plan_step ?? 0;
  const active = task?.status === "running" || task?.status === "awaiting_handoff";
  const handoffId = inputEnabled && task?.status === "awaiting_handoff" && !task.pending_handoff?.resolved
    && !["plan_review", "clarification"].includes(task.pending_handoff?.type)
    ? task.pending_handoff?.id : null;

  const handleSaveField = async (key) => {
    await onUpdateVaultField(key, editValue);
    setEditingKey(null);
    setEditValue("");
  };

  return (
    <section className="flex h-full flex-col bg-slate-950">
      {/* Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900/50 px-4 py-2">
        <div className="flex flex-wrap gap-1.5">
          {[
            { id: "portal", label: "Browse portal" },
            { id: "browser", label: "Task view" },
            { id: "dom", label: `DOM Elements (${elements.length})` },
            { id: "vault", label: "Vault Reference" },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => setActiveTab(tab.id)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                activeTab === tab.id
                  ? "bg-slate-800 text-white"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {task?.confirmation_reference && (
          <span className="rounded bg-emerald-500/20 px-2 py-0.5 text-[11px] font-semibold text-emerald-300">
            Ref: {task.confirmation_reference}
          </span>
        )}
      </div>

      {/* Tab Content */}
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <div className={activeTab === "portal" ? "h-full" : "hidden"}>
          <PortalView key={choice} url={startUrl} practice={choice === "practice"} local={choice === "local"} />
        </div>
        {(activeTab === "browser" || handoffId) && (
          <div className={activeTab === "browser" ? "flex h-full flex-col gap-3" : "hidden"}>
            {plan.length > 0 && (
              <details className="rounded-lg border border-slate-800 bg-slate-900/60 px-3 py-2 text-xs">
                <summary className="cursor-pointer text-slate-200">
                  {planStep >= plan.length ? "Plan complete" :
                    `Plan · ${planStep + 1} of ${plan.length} · ${plan[planStep]}`}
                </summary>
                <ol className="mt-2 max-h-28 list-decimal space-y-1 overflow-auto pl-5 text-slate-400">
                  {plan.map((step, index) => (
                    <li key={index} aria-current={index === planStep ? "step" : undefined}
                      className={index === planStep ? "font-medium text-indigo-200" : ""}>{step}</li>
                  ))}
                </ol>
              </details>
            )}
            {/* Browser URL Bar */}
            <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs">
              <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-400">
                URL
              </span>
              <span className="truncate font-mono text-slate-200">
                {task?.current_url || "No active browser session"}
              </span>
              {task?.page_title && (
                <span className="ml-auto truncate text-[11px] text-slate-400">
                  {task.page_title}
                </span>
              )}
            </div>

            {/* Live Viewport Screenshot */}
            <div className="relative flex flex-1 items-center justify-center overflow-hidden rounded-xl border border-slate-800 bg-slate-900/70">
              {task ? (
                <TaskViewport key={task.id}
                  task={task} handoffId={handoffId} onPendingChange={onInputPendingChange}
                  streamActive={active && activeTab === "browser"}
                />
              ) : (
                <div className="max-w-sm p-6 text-center text-xs text-slate-400">
                  <p className="font-semibold text-slate-200">
                    Task browser
                  </p>
                  <p className="mt-1 leading-relaxed">
                    Start a task to follow Saathi’s browser session here.
                  </p>
                </div>
              )}
            </div>

            {/* Recent Step Trace */}
            {logs.length > 0 && (
              <div className="max-h-32 overflow-y-auto rounded-lg border border-slate-800 bg-slate-900/60 p-2.5 text-[11px]">
                <div className="mb-1 font-semibold uppercase tracking-wider text-slate-400">
                  Execution Trace
                </div>
                {logs.slice(-5).map((log, i) => (
                  <div key={i} className="flex gap-2 py-0.5 font-mono text-slate-300">
                    <span className="text-indigo-400">#{log.step}</span>
                    <span className="text-slate-500">[{log.worker_role || "local"}]</span>
                    <span className="truncate">{log.outcome}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {activeTab === "dom" && (
          <div className="space-y-2">
            {elements.length === 0 ? (
              <p className="text-xs text-slate-400">
                No DOM elements extracted yet. Start a task to inspect visible interactive elements.
              </p>
            ) : (
              <div className="overflow-hidden rounded-lg border border-slate-800">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-900 text-[11px] uppercase text-slate-400">
                    <tr>
                      <th className="px-3 py-2">#</th>
                      <th className="px-3 py-2">Control</th>
                      <th className="px-3 py-2">Resolved Label</th>
                      <th className="px-3 py-2">Current Value</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/80 bg-slate-950">
                    {elements.map((el) => (
                      <tr key={el.index} className="hover:bg-slate-900/50">
                        <td className="px-3 py-1.5 font-mono text-indigo-400">[{el.index}]</td>
                        <td className="px-3 py-1.5 font-mono text-[11px] text-slate-300">
                          &lt;{el.tag}
                          {el.type ? ` type="${el.type}"` : ""}&gt;
                          {el.frame_index > 0 ? ` (frame ${el.frame_index})` : ""}
                        </td>
                        <td className="px-3 py-1.5 text-slate-200">{el.label || "(unlabeled)"}</td>
                        <td className="px-3 py-1.5 font-mono text-[11px] text-slate-400">
                          {el.value || "—"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}

        {activeTab === "vault" && vault && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-500/30 bg-indigo-950/30 p-3 text-xs">
              <div>
                <p className="font-semibold text-indigo-200">
                  Personal Vault · Reference Interface
                </p>
                <p className="mt-0.5 text-[11px] text-slate-300">{vault.note}</p>
              </div>
              <button
                type="button"
                onClick={onToggleRevealVault}
                className="rounded-md border border-indigo-500/40 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-indigo-200 hover:bg-slate-800"
              >
                {revealVault ? "Mask Values" : "Reveal Reference Values"}
              </button>
            </div>

            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                Profile Fields ({vault.fields.length})
              </h3>
              <div className="divide-y divide-slate-800 rounded-lg border border-slate-800 bg-slate-900/40">
                {vault.fields.map((f) => (
                  <div key={f.key} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs">
                    <div>
                      <div className="flex items-center gap-2">
                        <code className="font-mono text-indigo-300">{f.key}</code>
                        {f.sensitive && (
                          <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                            Sensitive Gate
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-slate-400">{f.label}</p>
                    </div>

                    {editingKey === f.key ? (
                      <div className="flex items-center gap-1.5">
                        <input
                          type="text"
                          value={editValue}
                          onChange={(e) => setEditValue(e.target.value)}
                          className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                        />
                        <button
                          type="button"
                          onClick={() => handleSaveField(f.key)}
                          className="rounded bg-indigo-600 px-2 py-1 text-[11px] font-semibold text-white"
                        >
                          Save
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingKey(null)}
                          className="rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-300"
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-[11px] text-slate-200">
                          {revealVault && f.raw_value !== null ? f.raw_value || "(empty)" : f.masked_value}
                        </span>
                        <button
                          type="button"
                          onClick={() => {
                            setEditingKey(f.key);
                            setEditValue(f.raw_value || "");
                          }}
                          className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:border-slate-500"
                        >
                          Edit
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div>
              <h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
                Supporting Documents ({vault.documents.length})
              </h3>
              <div className="grid gap-2 sm:grid-cols-2">
                {vault.documents.map((doc) => (
                  <div
                    key={doc.key}
                    className="rounded-lg border border-slate-800 bg-slate-900/50 p-3 text-xs"
                  >
                    <div className="flex items-center justify-between">
                      <code className="font-mono text-indigo-300">{doc.key}</code>
                      <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
                        Ready (Stub)
                      </span>
                    </div>
                    <p className="mt-1 text-slate-200">{doc.label}</p>
                    <p className="mt-0.5 text-[11px] text-slate-500">{doc.filename}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
