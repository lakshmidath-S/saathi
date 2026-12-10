import React, { useEffect, useState } from "react";
import { api, connectTaskSocket, newerTaskSnapshot, taskIsActive } from "./api";
import TopBar from "./components/TopBar";
import ChatPanel from "./components/ChatPanel";
import LiveWorkspacePanel from "./components/LiveWorkspacePanel";
import WorkersModal from "./components/WorkersModal";
import PortalPicker, { portalAddress } from "./components/PortalPicker";

export default function App() {
  const [workers, setWorkers] = useState([]);
  const [vault, setVault] = useState(null);
  const [revealVault, setRevealVault] = useState(false);
  const [task, setTask] = useState(null);
  const [portals, setPortals] = useState(null);
  const [choice, setChoice] = useState("practice");
  const [custom, setCustom] = useState("");
  const startUrl = choice === "custom" ? custom : portals?.[choice + "_url"];
  const [mode, setMode] = useState("ui_demo");
  const [workersOpen, setWorkersOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [inputPending, setInputPending] = useState(false);
  const [resolvingHandoff, setResolvingHandoff] = useState(false);
  const [errorBanner, setErrorBanner] = useState(null);
  const [reconnecting, setReconnecting] = useState(false);
  const activeTaskId = taskIsActive(task) ? task.id : null;

  useEffect(() => {
    let cancelled = false;
    Promise.all([api.getPortals(), api.getActiveTask()]).then(([options, active]) => {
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
    }).catch((err) => { if (!cancelled) setErrorBanner(err.message); });
    api.getWorkers(false).then(setWorkers).catch(() => {});
    api.getVault(false).then(setVault).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  useEffect(() => {
    setReconnecting(false);
    if (!activeTaskId) return;
    const ws = connectTaskSocket(activeTaskId,
      (snapshot) => setTask((current) => newerTaskSnapshot(current, snapshot)),
      setReconnecting,
      () => {
        setTask((current) => current?.id === activeTaskId ? null : current);
        setErrorBanner("The server no longer has this task. You can start a new one.");
      },
    );
    return () => ws.close();
  }, [activeTaskId]);

  const refreshVault = async (nextReveal = revealVault) => {
    const snap = await api.getVault(nextReveal);
    setVault(snap);
  };

  const handleStartTask = async (goal) => {
    if (!portalAddress(startUrl)) {
      setErrorBanner("Choose a portal and enter a valid HTTP or HTTPS address.");
      return false;
    }
    setBusy(true);
    setErrorBanner(null);
    try {
      const created = await api.startTask(goal, startUrl, mode);
      setTask(created);
      return true;
    } catch (err) {
      setErrorBanner(err.message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const handleSendFollowup = async (taskId, text) => {
    if (task?.id !== taskId || !taskIsActive(task) || !task.can_steer || stopping) return false;
    setBusy(true);
    try {
      const updated = await api.sendMessage(taskId, text);
      setTask((current) => newerTaskSnapshot(current, updated));
      return true;
    } catch (err) {
      setErrorBanner(err.message);
      if (err.status === 409) {
        const latest = await api.getTask(taskId).catch(() => null);
        if (latest) setTask((current) => newerTaskSnapshot(current, latest));
      }
      return false;
    } finally {
      setBusy(false);
    }
  };

  const handleResolveHandoff = async (reply) => {
    if (!task?.id || inputPending) return;
    setBusy(true);
    setResolvingHandoff(true);
    try {
      const updated = await api.submitHandoff(task.id, reply);
      setTask((current) => newerTaskSnapshot(current, updated));
      await refreshVault();
    } catch (err) {
      setErrorBanner(err.message);
    } finally {
      setResolvingHandoff(false);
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

  const handleToggleRevealVault = async () => {
    const next = !revealVault;
    setRevealVault(next);
    await refreshVault(next);
  };

  const handleUpdateVaultField = async (key, value) => {
    await api.updateVaultField(key, value);
    await refreshVault(revealVault);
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
          <PortalPicker portals={portals} choice={choice} onChoice={setChoice} custom={custom} onCustom={setCustom}
            locked={busy || Boolean(activeTaskId)} />
          <ChatPanel
            task={task}
            choice={choice}
            onStartTask={handleStartTask}
            onSendFollowup={handleSendFollowup}
            onResolveHandoff={handleResolveHandoff}
            inputPending={inputPending}
            busy={busy || stopping || !portals}
          />
        </div>
        <div className="h-full overflow-hidden lg:col-span-7">
          <LiveWorkspacePanel
            task={task}
            inputEnabled={!resolvingHandoff && !stopping && !reconnecting}
            onInputPendingChange={setInputPending}
            startUrl={startUrl}
            choice={choice}
            vault={vault}
            revealVault={revealVault}
            onToggleRevealVault={handleToggleRevealVault}
            onUpdateVaultField={handleUpdateVaultField}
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
