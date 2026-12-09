import React, { useState } from "react";
import { portalAddress } from "./PortalPicker";

const destinations = [
  ["Homepage", "#/home"],
  ["Verify PAN Status", "#/pre-login/verifyYourPAN"],
  ["Service directory", "#/portal/map"],
];

export default function PortalView({ url, practice, local }) {
  const [location, setLocation] = useState({ hash: "", visit: 0 });
  const address = portalAddress(url);
  if (!address) return <p className="p-4 text-sm text-slate-300">Choose a portal and enter a valid address to open it.</p>;
  const target = practice && location.hash ? new URL(location.hash, address).href : address;
  return (
    <div className="flex h-full min-h-0 flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        {practice ? (
          <label className="flex items-center gap-2 text-xs text-slate-300">Go to
            <select value="" onChange={e => setLocation({ hash: e.target.value, visit: location.visit + 1 })}
              className="rounded-md border border-slate-700 bg-slate-900 px-2 py-1.5 text-sm text-white">
              <option value="" disabled>Choose a page</option>
              {destinations.map(([name, hash]) => <option key={hash} value={hash}>{name}</option>)}
            </select>
          </label>
        ) : <span className="truncate text-xs text-slate-300">{address}</span>}
        <a href={target} target="_blank" rel="noopener noreferrer"
          className="rounded-md border border-slate-600 px-3 py-1.5 text-xs text-indigo-200 hover:bg-slate-800">Open in browser</a>
      </div>
      {practice || local ? (
        <iframe key={location.visit} src={target} title="Interactive portal" referrerPolicy="no-referrer"
          sandbox="allow-forms allow-scripts allow-same-origin allow-downloads"
          className="min-h-64 w-full flex-1 rounded-lg border border-slate-700 bg-white" />
      ) : <p className="text-sm text-slate-300">Open the custom portal in your browser to explore it, or start a task to follow Saathi’s session.</p>}
    </div>
  );
}
