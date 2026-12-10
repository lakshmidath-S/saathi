import React, { useState } from "react";

export default function TaskResult({ task }) {
  const [notice, setNotice] = useState("");
  const { outcome, status_text, reference, next_action } = task.result;
  const sections = [
    ["Requested task", task.goal], ["Finish line", task.finish_line], ["Outcome", outcome.replaceAll("_", " ")], ["Result", status_text],
    ["Reference", reference], ["Next action", next_action],
  ];
  const summary = sections.filter(([, value]) => value)
    .map(([label, value]) => `${label}\n${value}`).join("\n\n");

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(summary);
      setNotice("Copied to clipboard.");
    } catch {
      setNotice("Clipboard unavailable. Use Save to keep a text copy.");
    }
  };

  const save = () => {
    const url = URL.createObjectURL(new Blob([summary + "\n"], { type: "text/plain;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `saathi-result-${task.id}.txt`;
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    setNotice("Download requested.");
  };

  return (
    <section aria-label="Task result" className="rounded-lg border border-slate-600 bg-slate-900 p-4 text-sm">
      <h3 className="font-semibold text-white">Task result</h3>
      <dl className="mt-2 space-y-2">
        {sections.slice(1).filter(([, value]) => value).map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-slate-400">{label}</dt>
            <dd className="whitespace-pre-wrap break-words text-slate-100">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-3 flex gap-3 text-xs font-medium text-indigo-300">
        <button type="button" onClick={copy} className="underline">Copy result</button>
        <button type="button" onClick={save} className="underline">Save as text</button>
        <span role="status" className="text-slate-300">{notice}</span>
      </div>
    </section>
  );
}
