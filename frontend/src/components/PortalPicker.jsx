import React from "react";

export function portalAddress(value) {
  const text = (value || "").trim();
  if (!text || /\\/.test(text) || text.startsWith("//")) return "";
  try {
    const url = text.startsWith("/") ? new URL(text, window.location.origin) : new URL(text);
    return ["http:", "https:"].includes(url.protocol) && !url.username && !url.password ? url.href : "";
  } catch {
    return "";
  }
}

export default function PortalPicker({ portals, choice, onChoice, custom, onCustom, locked }) {
  return (
    <fieldset disabled={locked || !portals} className="space-y-2 border-b border-slate-800 bg-slate-900/50 p-4">
      <label htmlFor="portal-choice" className="block text-sm font-semibold text-white">Target portal</label>
      <select id="portal-choice" value={choice} onChange={e => onChoice(e.target.value)}
        className="w-full rounded-lg border border-slate-600 bg-slate-900 px-3 py-2 text-sm">
        <option value="practice">Income Tax e-Filing practice portal</option>
        <option value="local">Local income certificate demo</option>
        <option value="custom">Custom portal address</option>
      </select>
      {choice === "custom" && (
        <label className="block text-xs text-slate-300">
          Portal address
          <input value={custom} onChange={e => onCustom(e.target.value)} placeholder="https://…"
            className="mt-1 w-full rounded-lg border border-slate-600 bg-slate-950 px-3 py-2 text-sm" />
        </label>
      )}
    </fieldset>
  );
}
