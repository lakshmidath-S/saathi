import React, { useEffect, useRef, useState } from "react";

function HandoffCard({ handoff, onResolve, disabled }) {
  const [inputValue, setInputValue] = useState("");
  const [saveToVault, setSaveToVault] = useState(true);

  if (!handoff) return null;

  const needsTextInput = handoff.type === "missing_info" || handoff.type === "otp";
  const isCaptcha = handoff.type === "captcha";

  const handleSubmit = (approved) => {
    onResolve({
      handoff_id: handoff.id,
      approved,
      value: needsTextInput ? inputValue : null,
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

      {handoff.resolved ? (
        <p className="mt-2 text-[11px] font-medium text-emerald-300">
          Resolved ({handoff.approved ? "Approved / Submitted" : "Declined"})
        </p>
      ) : (
        <div className="mt-2.5 space-y-2">
          {needsTextInput && (
            <>
              <input
                type={handoff.type === "otp" ? "password" : "text"}
                aria-label={handoff.type === "otp" ? "Verification code" : handoff.field_key}
                inputMode={handoff.type === "otp" ? "numeric" : undefined}
                maxLength={handoff.field_key === "practice_otp" ? 6 : undefined}
                autoComplete="off"
                value={inputValue}
                onChange={(e) => setInputValue(e.target.value)}
                placeholder={
                  handoff.type === "otp"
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
              disabled={disabled || (needsTextInput && !inputValue.trim()) ||
                (handoff.field_key === "practice_otp" && !/^[0-9]{6}$/.test(inputValue))}
              onClick={() => handleSubmit(true)}
              className="rounded-md bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isCaptcha ? "CAPTCHA Solved · Resume" : handoff.type === "login" ? "Resume after login" :
                needsTextInput ? "Submit & Resume" : "Approve & Continue"}
            </button>
            {needsTextInput && handoff.manual_input_received && (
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
  const endRef = useRef(null);

  const messages = task?.messages || [];
  const isRunning = task?.status === "running" || task?.status === "awaiting_handoff";
  const starter = choice === "practice" ? "Verify PAN Status" :
    choice === "local" ? "Apply for an income certificate" : null;

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, task?.pending_handoff?.id]);

  const handleSend = (e) => {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed) return;
    setInput("");
    if (isRunning && task?.id) {
      onSendFollowup(trimmed);
    } else {
      onStartTask(trimmed);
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
                      onResolve={onResolveHandoff}
                      disabled={inputPending || busy || task.pending_handoff?.id !== msg.handoff.id}
                    />
                  )}
                </div>
              </div>
            );
          })
        )}
        <div ref={endRef} />
      </div>

      {/* Chat Composer */}
      <form onSubmit={handleSend} className="border-t border-slate-800 bg-slate-900/60 p-3">
        {!isRunning && starter && <button type="button" disabled={busy} onClick={() => onStartTask(starter)}
          className="mb-2 w-full rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50">
          {starter}
        </button>}
        <div className="flex gap-2">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              isRunning
                ? "Send a note or use the handoff card above..."
                : "Describe a task for this portal…"
            }
            className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={busy || !input.trim()}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isRunning ? "Send" : "Start"}
          </button>
        </div>
      </form>
    </section>
  );
}
