import React, { useEffect, useRef, useState } from "react";
import TaskResult from "./TaskResult";

function HandoffCard({ handoff, finishLine, canSteer, onResolve, disabled }) {
  const [inputValue, setInputValue] = useState("");
  const [editedFinishLine, setEditedFinishLine] = useState(null);
  const [saveToVault, setSaveToVault] = useState(true);

  if (!handoff) return null;

  const clarification = handoff.type === "clarification";
  const planReview = handoff.type === "plan_review";
  const finishLineValue = (editedFinishLine ?? finishLine ?? "").trim();
  const needsTextInput = handoff.type === "missing_info" || handoff.type === "otp" || clarification;
  const isCaptcha = handoff.type === "captcha";

  const handleSubmit = (approved) => {
    onResolve({
      handoff_id: handoff.id,
      approved,
      value: !approved ? null : planReview && finishLineValue !== finishLine?.trim()
        ? finishLineValue : needsTextInput ? inputValue.trim() : null,
      save_to_vault: handoff.type === "missing_info" ? saveToVault : false,
    });
  };

  return (
    <div className="mt-2 rounded-lg border border-amber-500/40 bg-amber-950/30 p-3 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-amber-200">{handoff.title}</span>
        <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-300">
          {handoff.type.replace("_", " ")}
        </span>
      </div>

      {handoff.target_label && (
        <p className="mt-1 text-[11px] text-slate-300">
          Target control: <code className="rounded bg-slate-900 px-1 py-0.5">{handoff.target_label}</code>
        </p>
      )}

      {handoff.superseded ? (
        <p className="mt-2 text-xs text-slate-300">Replaced by updated instructions</p>
      ) : handoff.resolved ? (
        <p className="mt-2 text-[11px] font-medium text-emerald-300">
          {handoff.approved ? planReview ? "Finish line reviewed" : clarification ? "Answer received" : "Handoff confirmed" : "Declined"}
        </p>
      ) : (
        <div className="mt-2.5 space-y-2">
          {planReview && (
            <label className="block font-medium text-amber-100">
              Finish when
              <textarea rows={3} value={editedFinishLine ?? finishLine ?? ""} disabled={disabled} readOnly={!canSteer}
                onChange={(event) => setEditedFinishLine(event.target.value)}
                className="mt-1 block w-full rounded border border-slate-700 bg-slate-950 p-2 font-normal text-white" />
            </label>
          )}
          {needsTextInput && (
            <>
              <input
                type={handoff.type === "otp" ? "password" : "text"}
                aria-label={clarification ? "Answer the question" : handoff.type === "otp" ? "Verification code" : handoff.field_key}
                inputMode={handoff.type === "otp" ? "numeric" : undefined}
                maxLength={handoff.field_key === "practice_otp" ? 6 : undefined}
                autoComplete="off"
                value={inputValue}
                onChange={(e) => setInputValue(e.target.value)}
                placeholder={
                  clarification ? "Your answer" : handoff.type === "otp"
                    ? "Enter the verification code"
                    : `Enter value for ${handoff.field_key}`
                }
                disabled={disabled}
                className="w-full rounded-md border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white focus:border-amber-400 focus:outline-none"
              />
              {handoff.type === "missing_info" && (
                <label className="flex items-center gap-2 text-[11px] text-slate-300">
                  <input
                    type="checkbox"
                    checked={saveToVault}
                    onChange={(e) => setSaveToVault(e.target.checked)}
                  />
                  Save this value to the Reference Vault
                </label>
              )}
            </>
          )}

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={disabled || (planReview && !finishLineValue) || (needsTextInput && !inputValue.trim()) ||
                (handoff.field_key === "practice_otp" && !/^[0-9]{6}$/.test(inputValue))}
              onClick={() => handleSubmit(true)}
              className="rounded-md bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {planReview ? (finishLineValue !== finishLine?.trim() ? "Revise plan" : "Confirm finish line") : clarification ? "Send answer" :
                isCaptcha ? "CAPTCHA Solved · Resume" : handoff.type === "login" ? "Resume after login" :
                needsTextInput ? "Submit & Resume" : "Approve & Continue"}
            </button>
            {needsTextInput && !clarification && handoff.manual_input_received && (
              <button type="button" disabled={disabled}
                onClick={() => onResolve({ handoff_id: handoff.id, approved: true, value: null, save_to_vault: false })}
                className="rounded-md border border-emerald-700 px-3 py-1.5 font-semibold text-emerald-200 hover:bg-emerald-950 disabled:opacity-50">
                Continue from Task view
              </button>
            )}
            <button
              type="button"
              disabled={disabled}
              onClick={() => handleSubmit(false)}
              className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-300 hover:bg-slate-800"
            >
              {handoff.field_key === "practice_otp" ? "Stop this check" : "Decline & Stop"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ChatPanel({
  task,
  choice,
  onStartTask,
  onSendFollowup,
  onResolveHandoff,
  inputPending,
  busy,
}) {
  const [input, setInput] = useState("");
  const [draftTaskId, setDraftTaskId] = useState(null);
  const sending = useRef(false);
  const endRef = useRef(null);

  const messages = task?.messages || [];
  const isRunning = task?.status === "running" || task?.status === "awaiting_handoff";
  const composerTaskId = isRunning ? task.id : null;
  const staleDraft = Boolean(input.trim()) && draftTaskId !== composerTaskId;
  const canCompose = !isRunning || task.can_steer === true;
  const starter = choice === "practice" ? "Verify PAN Status" :
    choice === "local" ? "Apply for an income certificate" : null;

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, task?.pending_handoff?.id, task?.result?.outcome]);

  const handleSend = async (e) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || busy || sending.current || staleDraft || !canCompose) return;
    sending.current = true;
    try {
      const accepted = draftTaskId ? await onSendFollowup(draftTaskId, trimmed) : await onStartTask(trimmed);
      if (accepted) {
        setInput("");
        setDraftTaskId(null);
      }
    } finally {
      sending.current = false;
    }
  };

  return (
    <section className="flex min-h-0 flex-1 flex-col border-r border-slate-800 bg-slate-950">
      {/* Chat Stream */}
      <div className="flex-1 space-y-3 overflow-y-auto p-4">
        {messages.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-sm text-slate-300">
            <h2 className="font-semibold text-white">{choice === "practice" ? "PAN verification" : "Start a task"}</h2>
            <p className="mt-2 leading-relaxed">
              {choice === "practice" ? "Saathi fills the fictional practice record. You enter the code from the simulator’s inbox and see the PAN status." :
                choice === "local" ? "Practise an income certificate application with the local form and reference vault." :
                "Enter a task for the selected portal below."}
            </p>
          </div>
        ) : (
          messages.map((msg) => {
            const isUser = msg.sender === "user";
            const isSystem = msg.sender === "system";
            return (
              <div
                key={msg.id}
                className={`flex flex-col ${isUser ? "items-end" : "items-start"}`}
              >
                <div
                  className={`max-w-[92%] rounded-xl px-3.5 py-2.5 text-xs leading-relaxed ${
                    isUser
                      ? "bg-indigo-600 text-white"
                      : isSystem
                      ? "border border-rose-500/30 bg-rose-950/30 text-rose-200"
                      : "border border-slate-800 bg-slate-900 text-slate-200"
                  }`}
                >
                  <div className="mb-1 flex items-center gap-2 text-[10px] uppercase tracking-wider opacity-70">
                    <span>{isUser ? "You" : isSystem ? "Policy / System" : "Saathi"}</span>
                    {msg.worker_role && (
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-indigo-300">
                        {msg.worker_role}
                      </span>
                    )}
                  </div>
                  <p className="whitespace-pre-wrap">{msg.text}</p>
                  {msg.handoff && (
                    <HandoffCard
                      handoff={task.pending_handoff?.id === msg.handoff.id ? task.pending_handoff : msg.handoff}
                      finishLine={task.finish_line}
                      canSteer={task.can_steer === true}
                      onResolve={onResolveHandoff}
                      disabled={inputPending || busy || task.pending_handoff?.id !== msg.handoff.id}
                    />
                  )}
                </div>
              </div>
            );
          })
        )}
        {task?.result && <TaskResult key={task.id} task={task} />}
        <div ref={endRef} />
      </div>

      {/* Chat Composer */}
      <form onSubmit={handleSend} className="border-t border-slate-800 bg-slate-900/60 p-3">
        {!isRunning && starter && <button type="button" disabled={busy} onClick={() => onStartTask(starter)}
          className="mb-2 w-full rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50">
          {starter}
        </button>}
        {staleDraft && (
          <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-amber-200" role="status">
            <span>The task changed while you were writing.</span>
            {canCompose && <button type="button" className="underline" onClick={() => setDraftTaskId(composerTaskId)}>
              {isRunning ? "Use for this task" : "Use as a new task"}
            </button>}
            <button type="button" className="underline" onClick={() => setInput("")}>Discard draft</button>
          </div>
        )}
        <div className="flex gap-2">
          <input
            type="text"
            value={input}
            disabled={!canCompose || busy}
            onChange={(e) => {
              if (!input.trim()) setDraftTaskId(composerTaskId);
              setInput(e.target.value);
            }}
            placeholder={
              isRunning
                ? canCompose ? "Give Saathi a direction for this task…" : "Use the handoff card during guided practice"
                : "Describe a task for this portal…"
            }
            className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={busy || !canCompose || staleDraft || !input.trim()}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isRunning ? "Send direction" : "Start"}
          </button>
        </div>
      </form>
    </section>
  );
}
