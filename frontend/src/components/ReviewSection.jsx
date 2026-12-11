import React, { useEffect, useState } from "react";
import { api } from "../api";

function PagePreviewWidget({ docId, pageNumber, displayName }) {
  const [open, setOpen] = useState(false);
  const [blobUrl, setBlobUrl] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    if (!open) return undefined;
    let active = true;
    let createdUrl = null;
    const controller = new AbortController();
    setLoading(true);
    setError(null);

    api
      .fetchPagePreviewBlob(docId, pageNumber, controller.signal)
      .then((blob) => {
        if (!active) return;
        createdUrl = URL.createObjectURL(blob);
        setBlobUrl(createdUrl);
        setLoading(false);
      })
      .catch((err) => {
        if (!active || err.name === "AbortError") return;
        setError(err.message || "Preview unavailable.");
        setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
      if (createdUrl) URL.revokeObjectURL(createdUrl);
      setBlobUrl(null);
    };
  }, [open, docId, pageNumber]);

  return (
    <div className="mt-1">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[11px] text-indigo-300 hover:border-indigo-500/60"
      >
        {open ? `Hide ${displayName} p.${pageNumber}` : `Preview ${displayName} p.${pageNumber}`}
      </button>
      {open && (
        <div className="mt-1.5 rounded border border-slate-700 bg-slate-950 p-2">
          {loading && <p className="text-[11px] text-slate-400">Loading page {pageNumber} preview…</p>}
          {error && <p className="text-[11px] text-rose-300">{error}</p>}
          {blobUrl && (
            <img
              src={blobUrl}
              alt={`${displayName} page ${pageNumber}`}
              className="max-h-48 max-w-full rounded object-contain"
            />
          )}
        </div>
      )}
    </div>
  );
}

export default function ReviewSection({
  batch,
  vaultFields,
  reviewDrafts,
  onChangeDraft,
  onConfirmReview,
  confirmBusy,
  confirmResult,
  confirmError,
  onRetryExtraction,
}) {
  if (!batch || batch.status === "canceled") return null;

  const review = batch.review;
  const groups = review?.groups || [];
  const skipped = review?.skipped_existing || [];
  const failures = review?.page_failures || [];

  if (batch.status === "extracting" && groups.length === 0) {
    return (
      <section aria-label="Extraction in progress" className="rounded-lg border border-sky-500/30 bg-sky-950/20 p-3 text-xs text-sky-200">
        Extracting document pages on the vision worker…
      </section>
    );
  }

  if (!review) return null;

  const readyDecisionCount = groups.filter((g) => {
    const d = reviewDrafts[g.group_id];
    return Boolean(d && d.action);
  }).length;

  return (
    <section aria-labelledby="vault-review-heading" className="space-y-3 rounded-lg border border-indigo-500/30 bg-slate-900/50 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 id="vault-review-heading" className="font-semibold text-white">
            Review extracted proposals ({groups.length} pending)
          </h3>
          <p className="text-[11px] text-slate-400">
            Nothing is saved to your profile until you confirm. Review generation #{review.review_generation}.
          </p>
        </div>
        {groups.length > 0 && (
          <button
            type="button"
            disabled={confirmBusy || readyDecisionCount === 0}
            onClick={onConfirmReview}
            className="rounded-md bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {confirmBusy ? "Saving…" : `Confirm choices (${readyDecisionCount})`}
          </button>
        )}
      </div>

      {confirmError && (
        <div role="alert" className="rounded border border-rose-500/40 bg-rose-950/40 px-2.5 py-1.5 text-[11px] text-rose-200">
          {confirmError}
        </div>
      )}

      {confirmResult && (
        <div role="status" className="rounded border border-emerald-500/40 bg-emerald-950/30 px-2.5 py-1.5 text-[11px] text-emerald-200">
          Saved {confirmResult.added_fields.length} field(s), {confirmResult.added_custom_keys.length} new key(s).
          Skipped existing: {confirmResult.skipped_existing.length}. Dismissed: {confirmResult.dismissed.length}.
          Remaining unresolved: {confirmResult.unresolved_count}.
        </div>
      )}

      {failures.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-amber-500/40 bg-amber-950/30 p-2.5 text-[11px] text-amber-200">
          <div>
            <p className="font-semibold">{failures.length} page(s) failed extraction</p>
            <p className="text-amber-200/80">{failures[0].error_message}</p>
          </div>
          <button
            type="button"
            onClick={onRetryExtraction}
            className="rounded bg-amber-600 px-2.5 py-1 font-semibold text-white hover:bg-amber-500"
          >
            Retry failed pages
          </button>
        </div>
      )}

      {skipped.length > 0 && (
        <div className="rounded border border-slate-800 bg-slate-950/60 p-2.5">
          <p className="font-medium text-slate-300">
            Already saved — skipped automatically ({skipped.length})
          </p>
          <ul className="mt-1 space-y-1 text-[11px] text-slate-400">
            {skipped.map((s) => (
              <li key={s.key}>
                <code className="text-indigo-300">{s.key}</code> ({s.label}) — seen in{" "}
                {s.sources.map((src) => `${src.display_name} p.${src.page_number}`).join(", ")}
              </li>
            ))}
          </ul>
        </div>
      )}

      {groups.length === 0 ? (
        <p className="text-[11px] text-slate-400">
          No pending proposals left in this batch.
        </p>
      ) : (
        <div className="space-y-3">
          {groups.map((grp) => {
            const draft = reviewDrafts[grp.group_id] || {};
            const isSuggested = grp.kind === "suggested";
            const firstOpt = grp.options[0];
            return (
              <fieldset
                key={grp.group_id}
                className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3"
              >
                <legend className="sr-only">{grp.label}</legend>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold text-white">{grp.label}</span>
                    <code className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] text-indigo-300">
                      {grp.canonical_key}
                    </code>
                    {isSuggested && (
                      <span className="rounded bg-purple-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-purple-200">
                        Proposed new key
                      </span>
                    )}
                    {grp.has_conflict && (
                      <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-200">
                        Conflict · Choose one
                      </span>
                    )}
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {!isSuggested && !grp.has_conflict && firstOpt && !firstOpt.requires_edit && (
                      <button
                        type="button"
                        onClick={() =>
                          onChangeDraft(grp.group_id, {
                            action: "accept",
                            optionId: firstOpt.option_id,
                            editedValue: "",
                          })
                        }
                        aria-pressed={draft.action === "accept" && draft.optionId === firstOpt.option_id}
                        className={`rounded px-2 py-1 text-[11px] font-medium ${
                          draft.action === "accept" && draft.optionId === firstOpt.option_id
                            ? "bg-emerald-600 text-white"
                            : "border border-slate-700 text-slate-200 hover:border-emerald-500/60"
                        }`}
                      >
                        Accept
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() =>
                        onChangeDraft(grp.group_id, {
                          action: isSuggested ? "approve_custom" : "correct",
                          optionId: draft.optionId || firstOpt?.option_id || null,
                          editedValue: draft.editedValue ?? firstOpt?.value ?? "",
                          customLabel: draft.customLabel ?? grp.label,
                          customKey: draft.customKey ?? grp.canonical_key,
                          customSensitive: draft.customSensitive ?? true,
                        })
                      }
                      aria-pressed={draft.action === "correct" || draft.action === "approve_custom"}
                      className={`rounded px-2 py-1 text-[11px] font-medium ${
                        draft.action === "correct" || draft.action === "approve_custom"
                          ? "bg-indigo-600 text-white"
                          : "border border-slate-700 text-slate-200 hover:border-indigo-500/60"
                      }`}
                    >
                      {isSuggested ? "Approve new key" : "Correct"}
                    </button>
                    {isSuggested && (
                      <button
                        type="button"
                        onClick={() =>
                          onChangeDraft(grp.group_id, {
                            action: "map_existing",
                            optionId: draft.optionId || firstOpt?.option_id || null,
                            targetKey: draft.targetKey || vaultFields?.[0]?.key || "",
                          })
                        }
                        aria-pressed={draft.action === "map_existing"}
                        className={`rounded px-2 py-1 text-[11px] font-medium ${
                          draft.action === "map_existing"
                            ? "bg-sky-600 text-white"
                            : "border border-slate-700 text-slate-200 hover:border-sky-500/60"
                        }`}
                      >
                        Map to existing
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() =>
                        onChangeDraft(grp.group_id, {
                          action: isSuggested ? "dismiss" : "skip",
                        })
                      }
                      aria-pressed={draft.action === "skip" || draft.action === "dismiss"}
                      className={`rounded px-2 py-1 text-[11px] font-medium ${
                        draft.action === "skip" || draft.action === "dismiss"
                          ? "bg-slate-700 text-white"
                          : "border border-slate-700 text-slate-300 hover:border-slate-500"
                      }`}
                    >
                      {isSuggested ? "Dismiss" : "Skip"}
                    </button>
                  </div>
                </div>

                {/* Candidate alternatives with source evidence & page previews */}
                <div className="space-y-2">
                  {grp.options.map((opt) => {
                    const checked =
                      (draft.action === "accept" || draft.action === "approve_custom" || draft.action === "map_existing") &&
                      draft.optionId === opt.option_id;
                    return (
                      <div
                        key={opt.option_id}
                        className={`rounded border p-2 ${
                          checked ? "border-emerald-500/60 bg-emerald-950/20" : "border-slate-800 bg-slate-900/60"
                        }`}
                      >
                        <label className="flex cursor-pointer items-start gap-2">
                          <input
                            type="radio"
                            name={`choice-${grp.group_id}`}
                            checked={checked}
                            onChange={() =>
                              onChangeDraft(grp.group_id, {
                                action: isSuggested ? "approve_custom" : opt.requires_edit ? "correct" : "accept",
                                optionId: opt.option_id,
                                editedValue: opt.requires_edit ? opt.value : "",
                                customLabel: draft.customLabel ?? grp.label,
                                customKey: draft.customKey ?? grp.canonical_key,
                                customSensitive: draft.customSensitive ?? true,
                              })
                            }
                            className="mt-0.5"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono text-xs font-semibold text-white">{opt.value}</span>
                              {opt.warnings.map((w) => (
                                <span key={w} className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] text-amber-300">
                                  {w.replaceAll("_", " ")}
                                </span>
                              ))}
                            </div>
                            <div className="mt-1 space-y-1 text-[11px] text-slate-400">
                              {opt.sources.map((src, sidx) => (
                                <div key={`${src.doc_id}-${src.page_number}-${sidx}`}>
                                  <span>
                                    Source: <strong className="text-slate-300">{src.display_name}</strong> · Page{" "}
                                    {src.page_number} · {src.source_label}:{" "}
                                    <span className="italic text-slate-300">“{src.evidence}”</span>
                                  </span>
                                  <PagePreviewWidget
                                    docId={src.doc_id}
                                    pageNumber={src.page_number}
                                    displayName={src.display_name}
                                  />
                                </div>
                              ))}
                            </div>
                          </div>
                        </label>
                      </div>
                    );
                  })}
                </div>

                {/* Inline editor for Correct or Approve New Key or Map to Existing */}
                {(draft.action === "correct" || draft.action === "approve_custom") && (
                  <div className="grid gap-2 rounded border border-slate-800 bg-slate-900/70 p-2 sm:grid-cols-2">
                    <label className="block text-[11px] text-slate-300">
                      Confirmed value
                      <input
                        type="text"
                        aria-label={`Confirmed value for ${grp.canonical_key}`}
                        value={draft.editedValue ?? ""}
                        onChange={(e) =>
                          onChangeDraft(grp.group_id, {
                            ...draft,
                            editedValue: e.target.value,
                          })
                        }
                        className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                      />
                    </label>
                    {draft.action === "approve_custom" && (
                      <label className="block text-[11px] text-slate-300">
                        New field label (saved as <code>{draft.customKey || grp.canonical_key}</code>)
                        <input
                          type="text"
                          aria-label={`Custom label for ${grp.canonical_key}`}
                          value={draft.customLabel ?? grp.label}
                          onChange={(e) =>
                            onChangeDraft(grp.group_id, {
                              ...draft,
                              customLabel: e.target.value,
                            })
                          }
                          className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                        />
                      </label>
                    )}
                  </div>
                )}

                {draft.action === "map_existing" && (
                  <label className="block rounded border border-slate-800 bg-slate-900/70 p-2 text-[11px] text-slate-300">
                    Map to existing profile field
                    <select
                      aria-label={`Target field for ${grp.canonical_key}`}
                      value={draft.targetKey || ""}
                      onChange={(e) =>
                        onChangeDraft(grp.group_id, {
                          ...draft,
                          targetKey: e.target.value,
                        })
                      }
                      className="mt-1 w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                    >
                      {(vaultFields || []).map((f) => (
                        <option key={f.key} value={f.key}>
                          {f.label} ({f.key})
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </fieldset>
            );
          })}
        </div>
      )}
    </section>
  );
}
