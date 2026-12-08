import React, { useEffect, useRef, useState } from "react";
import { api, connectTaskSocket } from "./api";
import TopBar from "./components/TopBar";
import ChatPanel from "./components/ChatPanel";
import LiveWorkspacePanel from "./components/LiveWorkspacePanel";
import WorkersModal from "./components/WorkersModal";

export default function App() {
  const [workers, setWorkers] = useState([]);
  const [vault, setVault] = useState(null);
  const [revealVault, setRevealVault] = useState(false);
  const [task, setTask] = useState(null);
  const [startUrl, setStartUrl] = useState("/sim-portal");
  const [mode, setMode] = useState("ui_demo");
  const [workersOpen, setWorkersOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [errorBanner, setErrorBanner] = useState(null);
  const socketRef = useRef(null);

  useEffect(() => {
    api.getWorkers(false).then(setWorkers).catch(() => {});
    api.getVault(false).then(setVault).catch(() => {});
    api.getActiveTask().then((t) => {
      if (t) setTask(t);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (!task?.id) return;
    if (socketRef.current) {
      socketRef.current.close();
    }
    const ws = connectTaskSocket(task.id, (nextState) => {
      setTask(nextState);
    });
    socketRef.current = ws;
    return () => ws.close();
  }, [task?.id]);

  const refreshVault = async (nextReveal = revealVault) => {
    const snap = await api.getVault(nextReveal);
    setVault(snap);
  };

  const handleStartTask = async (goal) => {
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
      setTask(updated);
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
      setTask(updated);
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
      setTask(stopped);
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

      {errorBanner && (
        <div className="flex items-center justify-between border-b border-rose-500/40 bg-rose-950/60 px-4 py-1.5 text-xs text-rose-200">
          <span>{errorBanner}</span>
          <button type="button" onClick={() => setErrorBanner(null)} className="underline">
            Dismiss
          </button>
        </div>
      )}

      <main className="grid flex-1 grid-cols-1 overflow-hidden lg:grid-cols-12">
        <div className="h-full overflow-hidden lg:col-span-5">
          <ChatPanel
            task={task}
            startUrl={startUrl}
            onStartUrlChange={setStartUrl}
            onStartTask={handleStartTask}
            onSendFollowup={handleSendFollowup}
            onResolveHandoff={handleResolveHandoff}
            busy={busy}
          />
        </div>
        <div className="h-full overflow-hidden lg:col-span-7">
          <LiveWorkspacePanel
            task={task}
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
