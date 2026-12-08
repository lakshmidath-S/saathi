import React, { useEffect, useRef, useState } from "react";

const STARTER_PROMPTS = [
  "I want to apply for an income certificate.",
  "Help me fill the simulated e-District income certificate form using my vault.",
];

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
                type="text"
                value={inputValue}
                onChange={(e) => setInputValue(e.target.value)}
                placeholder={
                  handoff.type === "otp"
                    ? "Enter OTP code (e.g. 482910)"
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
              disabled={disabled || (needsTextInput && !inputValue.trim())}
              onClick={() => handleSubmit(true)}
              className="rounded-md bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isCaptcha ? "CAPTCHA Solved · Resume" : needsTextInput ? "Submit & Resume" : "Approve & Continue"}
            </button>
            <button
              type="button"
              disabled={disabled}
              onClick={() => handleSubmit(false)}
              className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-300 hover:bg-slate-800"
            >
              Decline / Skip
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export default function ChatPanel({
  task,
  startUrl,
  onStartUrlChange,
  onStartTask,
  onSendFollowup,
  onResolveHandoff,
  busy,
}) {
  const [input, setInput] = useState("");
  const endRef = useRef(null);

  const messages = task?.messages || [];
  const isRunning = task?.status === "running" || task?.status === "awaiting_handoff";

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
    <section className="flex h-full flex-col border-r border-slate-800 bg-slate-950">
      {/* Portal URL bar */}
      <div className="border-b border-slate-800 bg-slate-900/50 p-3">
        <label className="mb-1 block text-[11px] font-medium uppercase tracking-wider text-slate-400">
          Target Portal URL
        </label>
        <div className="flex gap-2">
          <input
            type="text"
            value={startUrl}
            onChange={(e) => onStartUrlChange(e.target.value)}
            placeholder="/sim-portal or https://..."
            className="flex-1 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="button"
            onClick={() => onStartUrlChange("/sim-portal")}
            className="rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-[11px] text-slate-300 hover:border-slate-500"
          >
            Sim Portal
          </button>
        </div>
      </div>

      {/* Chat Stream */}
      <div className="flex-1 space-y-3 overflow-y-auto p-4">
        {messages.length === 0 ? (
          <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-4 text-xs text-slate-300">
            <p className="font-semibold text-white">Welcome to Saathi</p>
            <p className="mt-1 leading-relaxed text-slate-400">
              Ask Saathi to complete an administrative workflow. Personal data stays inside the
              Vault reference and is resolved locally by Playwright — workers only receive field
              key names.
            </p>
            <div className="mt-3 flex flex-col gap-1.5">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => onStartTask(prompt)}
                  className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-left text-xs text-indigo-300 hover:border-indigo-500/60 hover:bg-slate-900"
                >
                  “{prompt}”
                </button>
              ))}
            </div>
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
                      handoff={msg.handoff}
                      onResolve={onResolveHandoff}
                      disabled={busy}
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
        <div className="flex gap-2">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              isRunning
                ? "Send a note or use the handoff card above..."
                : "Ask Saathi to handle a task (e.g. Apply for an income certificate)..."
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
