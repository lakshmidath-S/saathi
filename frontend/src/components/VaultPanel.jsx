import React, { useRef, useState } from "react";

const DOC_ROLES = [
  { value: "", label: "Unassigned role" },
  { value: "aadhaar_card", label: "Identity proof (aadhaar_card)" },
  { value: "income_proof", label: "Income proof (income_proof)" },
  { value: "self_declaration", label: "Self-declaration (self_declaration)" },
];

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return "0 B";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function VaultPanel({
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
  onUpdateField,
  reviewSlot,
}) {
  const fileInputRef = useRef(null);
  const [editingKey, setEditingKey] = useState(null);
  const [editValue, setEditValue] = useState("");
  const [editRevision, setEditRevision] = useState(0);
  const [editError, setEditError] = useState(null);
  const [savingKey, setSavingKey] = useState(false);

  const visionWorker = (workers || []).find((w) => w.role === "vision");
  const visionOffline = !visionWorker || !visionWorker.enabled || visionWorker.status === "offline";
  const isExtracting = batch?.status === "extracting";

  if (!vault && vaultError) {
    return (
      <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-4 text-xs text-rose-200">
        <p className="font-semibold">Could not load Vault</p>
        <p className="mt-1">{vaultError}</p>
        <button
          type="button"
          onClick={onRetryVault}
          className="mt-3 rounded bg-rose-600 px-3 py-1.5 font-semibold text-white hover:bg-rose-500"
        >
          Retry
        </button>
      </div>
    );
  }

  if (!vault) {
    return (
      <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-4 text-xs text-slate-300">
        Loading vault…
      </div>
    );
  }

  const handleFilesChosen = async (e) => {
    const selected = Array.from(e.target.files || []);
    e.target.value = "";
    if (selected.length === 0) return;
    await onSelectFiles(selected);
  };

  const handleStartEdit = async (field) => {
    setEditError(null);
    setSavingKey(true);
    try {
      const detail = await onRevealField(field.key);
      setEditingKey(field.key);
      setEditValue(detail.value || "");
      setEditRevision(detail.revision);
    } catch (err) {
      setEditError(err.message || "Could not reveal field for editing.");
    } finally {
      setSavingKey(false);
    }
  };

  const handleSaveEdit = async (key) => {
    setEditError(null);
    setSavingKey(true);
    try {
      await onUpdateField(key, editValue, editRevision);
      setEditingKey(null);
      setEditValue("");
    } catch (err) {
      if (err.code === "stale_revision" && typeof err.currentRevision === "number") {
        setEditError("Profile changed while editing. Refreshing value before saving…");
        try {
          const fresh = await onRevealField(key);
          setEditRevision(fresh.revision);
        } catch {
          // Keep original error message if refresh also fails.
        }
      } else {
        setEditError(err.message || "Save failed.");
      }
    } finally {
      setSavingKey(false);
    }
  };

  const batchFiles = batch?.files || [];
  const retainedDocs = (vault.documents || []).filter((d) => d.available);
  const limits = vault.limits;

  return (
    <div className="space-y-4 text-xs">
      {/* Storage readiness / error banner */}
      {!vault.storage_ready && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-rose-200"
        >
          <div>
            <p className="font-semibold">Profile unavailable</p>
            <p className="mt-0.5 text-[11px] text-rose-200/90">
              {vault.storage_error_message || "Encrypted profile storage could not be opened."}
            </p>
          </div>
          <button
            type="button"
            onClick={onRetryVault}
            className="rounded-md bg-rose-600 px-3 py-1.5 font-semibold text-white hover:bg-rose-500"
          >
            Retry storage
          </button>
        </div>
      )}

      {vault.document_provider === "openrouter/free" ? (
        <section aria-label="Document extraction provider" className="rounded-lg border border-amber-700 bg-amber-950/30 p-3">
          <h3 className="font-semibold text-amber-200">OpenRouter Free · Laptop test</h3>
          <p className="text-sm text-amber-100">Use synthetic documents. Choosing files sends each page to OpenRouter for extraction. This test profile expires when the server stops.</p>
        </section>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-900/60 p-3">
          <div>
            <p className="font-semibold text-slate-100">
              Personal Vault · Session <code className="text-indigo-300">{vault.session_id.slice(0, 8)}</code>
            </p>
            <p className="mt-0.5 text-[11px] text-slate-400">
              Vision worker:{" "}
              <span
                className={
                  !visionWorker?.enabled
                    ? "text-amber-300"
                    : visionWorker.status === "online"
                    ? "text-emerald-300"
                    : visionWorker.status === "offline"
                    ? "text-rose-300"
                    : "text-slate-300"
                }
              >
                {!visionWorker
                  ? "unconfigured"
                  : !visionWorker.enabled
                  ? "disabled"
                  : `${visionWorker.status} (${visionWorker.model})`}
              </span>
              {mode === "ui_demo" ? " · Task mode: Guided practice" : ""}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onPingWorkers}
              className="rounded border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-200 hover:border-slate-500"
            >
              Check workers
            </button>
            {visionOffline && (
              <button
                type="button"
                onClick={onOpenWorkers}
                className="rounded border border-indigo-500/40 bg-indigo-950/60 px-2.5 py-1 text-[11px] font-medium text-indigo-200 hover:bg-indigo-900/60"
              >
                Configure
              </button>
            )}
          </div>
        </div>
      )}

      {/* Add documents */}
      <section aria-labelledby="vault-add-docs-heading" className="rounded-lg border border-slate-800 bg-slate-900/40 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 id="vault-add-docs-heading" className="font-semibold text-white">
              Add documents
            </h3>
            <p className="mt-0.5 text-[11px] text-slate-400">
              Select PDF, JPEG, or PNG files together
              {limits
                ? ` (up to ${limits.max_files_per_batch} files/batch, ${formatBytes(limits.max_file_bytes)}/file).`
                : "."}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              multiple
              accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
              aria-label="Add documents"
              onChange={handleFilesChosen}
              className="hidden"
            />
            <button
              type="button"
              disabled={isExtracting}
              onClick={() => fileInputRef.current?.click()}
              className="rounded-md bg-indigo-600 px-3 py-1.5 font-semibold text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              Choose files…
            </button>
          </div>
        </div>

        {uploadError && (
          <div role="alert" className="mt-2 rounded border border-rose-500/40 bg-rose-950/40 px-2.5 py-1.5 text-[11px] text-rose-200">
            {uploadError}
          </div>
        )}

        {/* Per-file progress & extraction controls */}
        {batch && (
          <div className="mt-3 space-y-2 border-t border-slate-800 pt-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[11px] font-medium text-slate-300">
                Batch <code className="text-indigo-300">{batch.batch_id}</code> · Status:{" "}
                <strong className="uppercase text-slate-100">{batch.status}</strong>
              </span>
              <div className="flex flex-wrap gap-1.5">
                {isExtracting && (
                  <button
                    type="button"
                    onClick={onCancelBatch}
                    className="rounded border border-rose-500/40 bg-rose-950/50 px-2.5 py-1 text-[11px] font-medium text-rose-200 hover:bg-rose-900/50"
                  >
                    Cancel extraction
                  </button>
                )}
                {!isExtracting &&
                  batchFiles.some(
                    (f) => f.status === "ready" || (f.page_failures && f.page_failures.length > 0) || (f.status === "failed" && f.size_bytes > 0),
                  ) && (
                    <button
                      type="button"
                      onClick={onRetryExtraction}
                      className="rounded bg-indigo-600 px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-indigo-500"
                    >
                      {batch.status === "registered" ? "Extract details" : "Retry extraction"}
                    </button>
                  )}
              </div>
            </div>

            <ul className="divide-y divide-slate-800 rounded border border-slate-800 bg-slate-950/60">
              {batchFiles.map((f) => {
                const local = uploadStates?.[f.doc_id];
                const effectiveStatus = local?.status === "uploading" ? "uploading" : f.status;
                const errMsg = local?.error || f.error_message || f.page_failures?.[0]?.error_message;
                const canRetryUpload = Boolean(local?.file) && f.size_bytes === 0 && effectiveStatus === "failed";
                const canRetryPages = (f.page_failures?.length > 0 || (f.status === "failed" && f.size_bytes > 0)) && !isExtracting;
                return (
                  <li key={f.doc_id} className="flex flex-wrap items-center justify-between gap-2 px-2.5 py-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <span className="truncate font-medium text-slate-100">{f.display_name}</span>
                        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] uppercase text-slate-300">
                          {effectiveStatus}
                        </span>
                        {f.page_count > 0 && (
                          <span className="text-[11px] text-slate-400">
                            {f.completed_pages}/{f.page_count} page{f.page_count === 1 ? "" : "s"}
                          </span>
                        )}
                      </div>
                      {errMsg && <p className="mt-0.5 text-[11px] text-rose-300">{errMsg}</p>}
                    </div>
                    <div className="flex items-center gap-1.5">
                      {canRetryUpload && (
                        <button
                          type="button"
                          onClick={() => onRetryFile(f.doc_id)}
                          className="rounded border border-amber-500/40 px-2 py-0.5 text-[11px] text-amber-200 hover:bg-amber-950/40"
                        >
                          Retry upload
                        </button>
                      )}
                      {canRetryPages && (
                        <button
                          type="button"
                          onClick={onRetryExtraction}
                          className="rounded border border-amber-500/40 px-2 py-0.5 text-[11px] text-amber-200 hover:bg-amber-950/40"
                        >
                          Retry
                        </button>
                      )}
                      {f.status !== "removed" && (
                        <button
                          type="button"
                          onClick={() => onDeleteDocument(f.doc_id)}
                          className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:border-rose-500/50 hover:text-rose-200"
                        >
                          Remove
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        )}
      </section>

      {/* Review slot (implemented in V6.2) */}
      {reviewSlot}

      {/* Saved profile */}
      <section aria-labelledby="vault-profile-heading">
        <div className="mb-2 flex items-center justify-between">
          <h3 id="vault-profile-heading" className="font-semibold uppercase tracking-wider text-slate-400">
            Saved Profile ({vault.fields.filter((f) => f.has_value).length}/{vault.fields.length} set · Rev {vault.revision})
          </h3>
        </div>
        {editError && (
          <div role="alert" className="mb-2 rounded border border-rose-500/40 bg-rose-950/40 px-2.5 py-1.5 text-[11px] text-rose-200">
            {editError}
          </div>
        )}
        <div className="divide-y divide-slate-800 rounded-lg border border-slate-800 bg-slate-900/40">
          {vault.fields.map((f) => (
            <div key={f.key} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
              <div>
                <div className="flex items-center gap-2">
                  <code className="font-mono text-indigo-300">{f.key}</code>
                  {f.sensitive && (
                    <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                      Sensitive Gate
                    </span>
                  )}
                  {f.is_custom && (
                    <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] text-emerald-300">
                      Custom
                    </span>
                  )}
                </div>
                <p className="text-[11px] text-slate-400">{f.label}</p>
              </div>

              {editingKey === f.key ? (
                <div className="flex items-center gap-1.5">
                  <input
                    type="text"
                    aria-label={`Edit ${f.key}`}
                    value={editValue}
                    onChange={(e) => setEditValue(e.target.value)}
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                  />
                  <button
                    type="button"
                    disabled={savingKey}
                    onClick={() => handleSaveEdit(f.key)}
                    className="rounded bg-indigo-600 px-2 py-1 text-[11px] font-semibold text-white disabled:opacity-50"
                  >
                    Save
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setEditingKey(null);
                      setEditError(null);
                    }}
                    className="rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-300"
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[11px] text-slate-200">{f.masked_value}</span>
                  <button
                    type="button"
                    disabled={!vault.storage_ready || savingKey}
                    onClick={() => handleStartEdit(f)}
                    className="rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:border-slate-500 disabled:opacity-40"
                  >
                    Edit
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      </section>

      {/* Documents for this session */}
      <section aria-labelledby="vault-session-docs-heading">
        <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
          <h3 id="vault-session-docs-heading" className="font-semibold uppercase tracking-wider text-slate-400">
            Documents for this session ({retainedDocs.length})
          </h3>
          <span className="text-[11px] text-slate-400">
            Kept in memory for attachments until removed or Saathi closes; your source files stay untouched.
          </span>
        </div>

        {retainedDocs.length === 0 ? (
          <p className="rounded-lg border border-slate-800 bg-slate-900/30 p-3 text-[11px] text-slate-400">
            No session documents uploaded yet. Choose PDF or image files above to extract details or keep them ready for form attachments.
          </p>
        ) : (
          <div className="grid gap-2 sm:grid-cols-2">
            {retainedDocs.map((doc) => (
              <div key={doc.doc_id || doc.key} className="rounded-lg border border-slate-800 bg-slate-900/50 p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-medium text-slate-100">{doc.display_name || doc.filename}</span>
                  <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[10px] uppercase text-emerald-300">
                    {doc.status}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-slate-400">
                  {doc.mime_type || "document"} · {formatBytes(doc.size_bytes)} · {doc.page_count} page
                  {doc.page_count === 1 ? "" : "s"}
                </p>
                <div className="mt-2 flex items-center justify-between gap-2">
                  <select
                    aria-label={`Role for ${doc.display_name || doc.filename}`}
                    value={doc.doc_role || ""}
                    onChange={(e) => onSetDocumentRole(doc.doc_id || doc.key, e.target.value)}
                    className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200"
                  >
                    {DOC_ROLES.map((r) => (
                      <option key={r.value} value={r.value}>
                        {r.label}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => onDeleteDocument(doc.doc_id || doc.key)}
                    className="rounded border border-slate-700 px-2 py-1 text-[11px] text-slate-300 hover:border-rose-500/50 hover:text-rose-200"
                  >
                    Remove
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
