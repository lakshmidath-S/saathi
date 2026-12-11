import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, connectTaskSocket, newerTaskSnapshot, taskIsActive, vaultSessionChanged } from "./api";
import TopBar from "./components/TopBar";
import ChatPanel from "./components/ChatPanel";
import LiveWorkspacePanel from "./components/LiveWorkspacePanel";
import ReviewSection from "./components/ReviewSection";
import WorkersModal from "./components/WorkersModal";
import PortalPicker, { portalAddress } from "./components/PortalPicker";

export default function App() {
  const [workers, setWorkers] = useState([]);
  const [vault, setVault] = useState(null);
  const [vaultError, setVaultError] = useState(null);
  const [batch, setBatch] = useState(null);
  const [uploadStates, setUploadStates] = useState({});
  const [uploadError, setUploadError] = useState(null);
  const [reviewDrafts, setReviewDrafts] = useState({});
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmResult, setConfirmResult] = useState(null);
  const [confirmError, setConfirmError] = useState(null);
  const [task, setTask] = useState(null);
  const [portals, setPortals] = useState(null);
  const [choice, setChoice] = useState("practice");
  const [custom, setCustom] = useState("");
  const startUrl = choice === "custom" ? custom : portals?.[choice + "_url"];
  const [mode, setMode] = useState("ui_demo");
  const [workersOpen, setWorkersOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [errorBanner, setErrorBanner] = useState(null);
  const [reconnecting, setReconnecting] = useState(false);
  const activeTaskId = taskIsActive(task) ? task.id : null;

  const sessionIdRef = useRef(null);
  const activeBatchIdRef = useRef(null);
  const localFilesRef = useRef({});

  const applyVaultSnapshot = useCallback((nextVault) => {
    setVault((prev) => {
      if (vaultSessionChanged(prev, nextVault)) {
        setBatch(null);
        setUploadStates({});
        setUploadError(null);
        setReviewDrafts({});
        setConfirmResult(null);
        setConfirmError(null);
        activeBatchIdRef.current = null;
        localFilesRef.current = {};
      }
      sessionIdRef.current = nextVault?.session_id || null;
      return nextVault;
    });
    setVaultError(null);
  }, []);

  const refreshVault = useCallback(async () => {
    try {
      const snap = await api.getVault();
      applyVaultSnapshot(snap);
      return snap;
    } catch (err) {
      setVaultError(err.message || "Failed to load vault.");
      return null;
    }
  }, [applyVaultSnapshot]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.getPortals(), api.getActiveTask()])
      .then(([options, active]) => {
        if (cancelled) return;
        setPortals(options);
        const url = active?.start_url || options.default_url;
        const local = url === options.local_url || url === portalAddress(options.local_url);
        if (local) setChoice("local");
        else if (url !== options.practice_url) {
          setCustom(url);
          setChoice("custom");
        }
        if (active) {
          setTask(active);
          setMode(active.mode);
        }
      })
      .catch((err) => {
        if (!cancelled) setErrorBanner(err.message);
      });

    api.getWorkers(false).then((list) => {
      if (!cancelled) setWorkers(list);
    }).catch(() => {});

    api.getVault()
      .then(async (snap) => {
        if (cancelled) return;
        applyVaultSnapshot(snap);
        const activeId = snap?.active_batches?.[0];
        if (activeId) {
          activeBatchIdRef.current = activeId;
          try {
            const loadedBatch = await api.getVaultBatch(activeId);
            if (!cancelled && sessionIdRef.current === snap.session_id) {
              setBatch(loadedBatch);
            }
          } catch {
            // Batch may have expired or been removed concurrently.
          }
        }
      })
      .catch((err) => {
        if (!cancelled) setVaultError(err.message || "Failed to load vault.");
      });

    return () => {
      cancelled = true;
    };
  }, [applyVaultSnapshot]);

  useEffect(() => {
    setReconnecting(false);
    if (!activeTaskId) return;
    const ws = connectTaskSocket(
      activeTaskId,
      (snapshot) => setTask((current) => newerTaskSnapshot(current, snapshot)),
      setReconnecting,
      () => {
        setTask((current) => (current?.id === activeTaskId ? null : current));
        setErrorBanner("The server no longer has this task. You can start a new one.");
      },
    );
    return () => ws.close();
  }, [activeTaskId]);

  // Poll active extraction batch cleanly with AbortController and session-change guard.
  const activeBatchId = batch?.batch_id || null;
  const isExtracting = batch?.status === "extracting";
  useEffect(() => {
    if (!activeBatchId || !isExtracting) return;
    let disposed = false;
    let inflight = null;

    const pollOnce = async () => {
      if (disposed) return;
      inflight?.abort();
      inflight = new AbortController();
      const targetSession = sessionIdRef.current;
      try {
        const next = await api.getVaultBatch(activeBatchId, inflight.signal);
        if (disposed || activeBatchIdRef.current !== activeBatchId || sessionIdRef.current !== targetSession) {
          return;
        }
        setBatch(next);
        if (next.status !== "extracting") {
          refreshVault();
        }
      } catch (err) {
        if (!disposed && err.name !== "AbortError") {
          if (err.status === 404) {
            refreshVault();
          }
        }
      }
    };

    const timer = setInterval(pollOnce, 250);
    return () => {
      disposed = true;
      clearInterval(timer);
      inflight?.abort();
    };
  }, [activeBatchId, isExtracting, refreshVault]);

  const handleRetryVault = async () => {
    setVaultError(null);
    try {
      const snap = await api.retryVault();
      applyVaultSnapshot(snap);
    } catch (err) {
      setVaultError(err.message || "Could not open vault storage.");
    }
  };

  const handleSelectFiles = async (selectedFiles) => {
    setUploadError(null);
    let registered;
    try {
      registered = await api.createVaultBatch(
        selectedFiles.map((f) => ({
          display_name: f.name,
          declared_size: f.size,
          mime_type: f.type || null,
        })),
      );
    } catch (err) {
      setUploadError(err.message || "Could not register selected files.");
      return;
    }

    const batchId = registered.batch_id;
    activeBatchIdRef.current = batchId;

    const initialUploadStates = {};
    registered.files.forEach((f, idx) => {
      localFilesRef.current[f.doc_id] = selectedFiles[idx];
      initialUploadStates[f.doc_id] = { status: "uploading", file: selectedFiles[idx], error: null };
    });
    setUploadStates(initialUploadStates);
    setBatch({
      batch_id: batchId,
      session_id: registered.session_id,
      status: "registered",
      review_generation: 0,
      files: registered.files.map((f) => ({ ...f, size_bytes: 0, page_count: 0, completed_pages: 0, page_failures: [] })),
      review: null,
    });

    let readyCount = 0;
    await Promise.all(
      registered.files.map(async (f, idx) => {
        const fileObj = selectedFiles[idx];
        try {
          await api.uploadVaultBatchFile(batchId, f.doc_id, fileObj);
          readyCount += 1;
          setUploadStates((prev) => ({
            ...prev,
            [f.doc_id]: { status: "ready", file: fileObj, error: null },
          }));
        } catch (err) {
          setUploadStates((prev) => ({
            ...prev,
            [f.doc_id]: { status: "failed", file: fileObj, error: err.message || "Upload failed." },
          }));
        }
      }),
    );

    if (activeBatchIdRef.current !== batchId) return;
    await refreshVault();

    if (readyCount > 0) {
      try {
        const started = await api.extractVaultBatch(batchId, true);
        if (activeBatchIdRef.current === batchId) {
          setBatch(started);
        }
      } catch (err) {
        setUploadError(err.message || "Could not start extraction.");
        try {
          const snapshot = await api.getVaultBatch(batchId);
          setBatch(snapshot);
        } catch {
          // Ignore follow-up read error.
        }
      }
    } else {
      try {
        const snapshot = await api.getVaultBatch(batchId);
        setBatch(snapshot);
      } catch {
        // Ignore follow-up read error.
      }
    }
  };

  const handleRetryFile = async (docId) => {
    const fileObj = localFilesRef.current[docId];
    const batchId = activeBatchIdRef.current;
    if (!fileObj || !batchId) return;
    setUploadError(null);
    setUploadStates((prev) => ({
      ...prev,
      [docId]: { status: "uploading", file: fileObj, error: null },
    }));
    try {
      await api.uploadVaultBatchFile(batchId, docId, fileObj);
      setUploadStates((prev) => ({
        ...prev,
        [docId]: { status: "ready", file: fileObj, error: null },
      }));
      await refreshVault();
      const started = await api.extractVaultBatch(batchId, true);
      setBatch(started);
    } catch (err) {
      setUploadStates((prev) => ({
        ...prev,
        [docId]: { status: "failed", file: fileObj, error: err.message || "Retry upload failed." },
      }));
      try {
        const snapshot = await api.getVaultBatch(batchId);
        setBatch(snapshot);
      } catch {
        // Ignore.
      }
    }
  };

  const handleRetryExtraction = async () => {
    const batchId = activeBatchIdRef.current;
    if (!batchId) return;
    setUploadError(null);
    try {
      const started = await api.extractVaultBatch(batchId, true);
      setBatch(started);
    } catch (err) {
      setUploadError(err.message || "Could not start extraction.");
    }
  };

  const handleCancelBatch = async () => {
    const batchId = activeBatchIdRef.current;
    if (!batchId) return;
    try {
      const canceled = await api.cancelVaultBatch(batchId);
      setBatch(canceled);
      await refreshVault();
    } catch (err) {
      setUploadError(err.message || "Could not cancel batch.");
    }
  };

  const handleDeleteDocument = async (docId) => {
    try {
      const res = await api.deleteVaultDocument(docId);
      delete localFilesRef.current[docId];
      if (res?.vault) applyVaultSnapshot(res.vault);
      if (activeBatchIdRef.current) {
        try {
          const nextBatch = await api.getVaultBatch(activeBatchIdRef.current);
          setBatch(nextBatch);
        } catch {
          // Batch may no longer exist.
        }
      }
    } catch (err) {
      setUploadError(err.message || "Could not remove document.");
    }
  };

  const handleSetDocumentRole = async (docId, role) => {
    try {
      await api.setDocumentRole(docId, role || null);
      await refreshVault();
    } catch (err) {
      setUploadError(err.message || "Could not update document role.");
    }
  };

  const handleRevealField = async (key) => {
    return api.getVaultField(key);
  };

  const handleUpdateVaultField = async (key, value, expectedRevision) => {
    const updatedVault = await api.updateVaultField(key, value, expectedRevision);
    applyVaultSnapshot(updatedVault);
    if (activeBatchIdRef.current) {
      try {
        const nextBatch = await api.getVaultBatch(activeBatchIdRef.current);
        setBatch(nextBatch);
      } catch {
        // Ignore.
      }
    }
  };

  const handleChangeReviewDraft = (groupId, nextDraft) => {
    setConfirmError(null);
    setReviewDrafts((prev) => ({ ...prev, [groupId]: nextDraft }));
  };

  const handleConfirmReview = async () => {
    const batchId = activeBatchIdRef.current;
    const review = batch?.review;
    if (!batchId || !review) return;

    const decisions = [];
    for (const grp of review.groups || []) {
      const draft = reviewDrafts[grp.group_id];
      if (!draft || !draft.action) continue;
      if (draft.action === "accept") {
        decisions.push({ group_id: grp.group_id, action: "accept", option_id: draft.optionId || null });
      } else if (draft.action === "correct") {
        decisions.push({ group_id: grp.group_id, action: "accept", edited_value: draft.editedValue || "" });
      } else if (draft.action === "approve_custom") {
        const edited = (draft.editedValue || "").trim();
        decisions.push({
          group_id: grp.group_id,
          action: "approve_custom",
          option_id: edited ? null : (draft.optionId || null),
          edited_value: edited || null,
          custom_key: draft.customKey || grp.canonical_key,
          custom_label: draft.customLabel || grp.label,
          custom_sensitive: draft.customSensitive ?? true,
        });
      } else if (draft.action === "map_existing") {
        decisions.push({
          group_id: grp.group_id,
          action: "map_existing",
          target_key: draft.targetKey,
          option_id: draft.optionId || null,
          edited_value: (draft.editedValue || "").trim() || null,
        });
      } else if (draft.action === "skip" || draft.action === "dismiss") {
        decisions.push({ group_id: grp.group_id, action: draft.action });
      }
    }
    if (decisions.length === 0) return;

    setConfirmBusy(true);
    setConfirmError(null);
    try {
      const res = await api.confirmVaultBatch(batchId, {
        review_generation: review.review_generation,
        decisions,
      });
      setConfirmResult(res);
      if (res.vault) applyVaultSnapshot(res.vault);
      setReviewDrafts((prev) => {
        const next = { ...prev };
        decisions.forEach((d) => {
          delete next[d.group_id];
        });
        return next;
      });
      const updatedBatch = await api.getVaultBatch(batchId);
      setBatch(updatedBatch);
    } catch (err) {
      setConfirmError(err.message || "Could not confirm review choices.");
      if (err.code === "stale_review") {
        try {
          const fresh = await api.getVaultBatch(batchId);
          setBatch(fresh);
          setReviewDrafts({});
        } catch {
          // Ignore.
        }
      }
    } finally {
      setConfirmBusy(false);
    }
  };

  const handleStartTask = async (goal) => {
    if (!portalAddress(startUrl)) {
      setErrorBanner("Choose a portal and enter a valid HTTP or HTTPS address.");
      return;
    }
    setBusy(true);
    setErrorBanner(null);
    try {
      const created = await api.startTask(goal, startUrl, mode);
      setTask(created);
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleSendFollowup = async (text) => {
    if (!task?.id) return;
    setBusy(true);
    try {
      const updated = await api.sendMessage(task.id, text);
      setTask((current) => newerTaskSnapshot(current, updated));
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleResolveHandoff = async (reply) => {
    if (!task?.id) return;
    setBusy(true);
    try {
      const updated = await api.submitHandoff(task.id, reply);
      setTask((current) => newerTaskSnapshot(current, updated));
      await refreshVault();
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setBusy(false);
    }
  };

  const handleMasterStop = async () => {
    if (!task?.id) return;
    setStopping(true);
    try {
      const stopped = await api.stopTask(task.id);
      setTask((current) => newerTaskSnapshot(current, stopped));
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setStopping(false);
    }
  };

  const handleSaveWorker = async (id, draft) => {
    await api.updateWorker(id, draft);
    const updated = await api.getWorkers(false);
    setWorkers(updated);
  };

  const handlePingAll = async () => {
    const pinged = await api.pingWorkers();
    setWorkers(pinged);
  };

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-slate-950 text-slate-100">
      <TopBar
        task={task}
        workers={workers}
        mode={mode}
        onModeChange={setMode}
        onOpenWorkers={() => setWorkersOpen(true)}
        onMasterStop={handleMasterStop}
        stopping={stopping}
      />

      {activeTaskId && reconnecting && (
        <div role="status" className="border-b border-amber-500/40 bg-amber-950/60 px-4 py-1.5 text-xs text-amber-200">
          Reconnecting to live task updates…
        </div>
      )}

      {errorBanner && (
        <div className="flex items-center justify-between border-b border-rose-500/40 bg-rose-950/60 px-4 py-1.5 text-xs text-rose-200">
          <span>{errorBanner}</span>
          <button type="button" onClick={() => setErrorBanner(null)} className="underline">
            Dismiss
          </button>
        </div>
      )}

      <main className="grid min-h-0 flex-1 grid-cols-1 grid-rows-2 overflow-hidden lg:grid-cols-12 lg:grid-rows-1">
        <div className="flex min-h-0 flex-col overflow-hidden lg:col-span-5">
          <PortalPicker
            portals={portals}
            choice={choice}
            onChoice={setChoice}
            custom={custom}
            onCustom={setCustom}
            locked={busy || Boolean(activeTaskId)}
          />
          <ChatPanel
            task={task}
            choice={choice}
            onStartTask={handleStartTask}
            onSendFollowup={handleSendFollowup}
            onResolveHandoff={handleResolveHandoff}
            onRefreshVault={refreshVault}
            busy={busy || !portals}
          />
        </div>
        <div className="h-full min-h-0 overflow-hidden lg:col-span-7">
          <LiveWorkspacePanel
            task={task}
            startUrl={startUrl}
            choice={choice}
            vault={vault}
            vaultError={vaultError}
            onRetryVault={handleRetryVault}
            workers={workers}
            mode={mode}
            onOpenWorkers={() => setWorkersOpen(true)}
            onPingWorkers={handlePingAll}
            batch={batch}
            uploadStates={uploadStates}
            uploadError={uploadError}
            onSelectFiles={handleSelectFiles}
            onRetryFile={handleRetryFile}
            onRetryExtraction={handleRetryExtraction}
            onCancelBatch={handleCancelBatch}
            onDeleteDocument={handleDeleteDocument}
            onSetDocumentRole={handleSetDocumentRole}
            onRevealField={handleRevealField}
            onUpdateVaultField={handleUpdateVaultField}
            reviewSlot={
              <ReviewSection
                batch={batch}
                vaultFields={vault?.fields || []}
                reviewDrafts={reviewDrafts}
                onChangeDraft={handleChangeReviewDraft}
                onConfirmReview={handleConfirmReview}
                confirmBusy={confirmBusy}
                confirmResult={confirmResult}
                confirmError={confirmError}
                onRetryExtraction={handleRetryExtraction}
              />
            }
          />
        </div>
      </main>

      <WorkersModal
        workers={workers}
        open={workersOpen}
        onClose={() => setWorkersOpen(false)}
        onSaveWorker={handleSaveWorker}
        onPingAll={handlePingAll}
      />
    </div>
  );
}
