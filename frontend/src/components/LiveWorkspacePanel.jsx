import React, { useEffect, useState } from "react";
import PortalView from "./PortalView";
import VaultPanel from "./VaultPanel";

export default function LiveWorkspacePanel({
  task,
  startUrl,
  choice,
  vault,
  vaultError,
  onRetryVault,
  workers,
  mode,
  onOpenWorkers,
  onPingWorkers,
  batch,
  uploadStates,
  uploadError,
  onSelectFiles,
  onRetryFile,
  onRetryExtraction,
  onCancelBatch,
  onDeleteDocument,
  onSetDocumentRole,
  onRevealField,
  onUpdateVaultField,
  reviewSlot,
}) {
  const [activeTab, setActiveTab] = useState("portal");
  useEffect(() => { setActiveTab("portal"); }, [choice]);
  useEffect(() => {
    if (task?.id) setActiveTab("browser");
  }, [task?.id, task?.pending_handoff?.id]);

  const elements = task?.dom_elements || [];
  const logs = task?.step_logs || [];

  return (
    <section className="flex h-full flex-col bg-slate-950">
      {/* Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 bg-slate-900/50 px-4 py-2">
        <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Workspace views">
          {[
            { id: "portal", label: "Browse portal" },
            { id: "browser", label: "Task view" },
            { id: "dom", label: `DOM Elements (${elements.length})` },
            { id: "vault", label: "Vault" },
          ].map((tab) => (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={activeTab === tab.id}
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

        {task && (
          <div className="flex items-center gap-3 text-[11px] text-slate-400">
            <span>
              Step <strong className="text-slate-200">{task.current_step}</strong>/{task.max_steps}
            </span>
            {task.confirmation_reference && (
              <span className="rounded bg-emerald-500/20 px-2 py-0.5 font-semibold text-emerald-300">
                Ref: {task.confirmation_reference}
              </span>
            )}
          </div>
        )}
      </div>

      {/* Tab Content */}
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <div className={activeTab === "portal" ? "h-full" : "hidden"}>
          <PortalView key={choice} url={startUrl} practice={choice === "practice"} local={choice === "local"} />
        </div>
        {activeTab === "browser" && (
          <div className="flex h-full flex-col gap-3">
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
              {task?.screenshot_b64 ? (
                <img
                  src={`data:image/jpeg;base64,${task.screenshot_b64}`}
                  alt="Live browser viewport"
                  className="max-h-full max-w-full object-contain"
                />
              ) : (
                <div className="max-w-sm p-6 text-center text-xs text-slate-400">
                  <p className="font-semibold text-slate-200">
                    {task?.status === "running" ? "Opening the portal…" : task?.status === "failed" ? "Portal session failed" : "Task browser"}
                  </p>
                  <p className="mt-1 leading-relaxed">
                    {task?.status === "failed" ? "See the task message for details." :
                      task?.status === "running" ? "The first screenshot will appear when the page is ready." :
                      "Start a task to follow Saathi’s browser session here."}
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

        {activeTab === "vault" && (
          <VaultPanel
            vault={vault}
            vaultError={vaultError}
            onRetryVault={onRetryVault}
            workers={workers}
            mode={mode}
            onOpenWorkers={onOpenWorkers}
            onPingWorkers={onPingWorkers}
            batch={batch}
            uploadStates={uploadStates}
            uploadError={uploadError}
            onSelectFiles={onSelectFiles}
            onRetryFile={onRetryFile}
            onRetryExtraction={onRetryExtraction}
            onCancelBatch={onCancelBatch}
            onDeleteDocument={onDeleteDocument}
            onSetDocumentRole={onSetDocumentRole}
            onRevealField={onRevealField}
            onUpdateField={onUpdateVaultField}
            reviewSlot={reviewSlot}
          />
        )}
      </div>
    </section>
  );
}
