import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "../api";
import { connectScreenStream } from "../screen-stream";

const viewportWidth = 1200;
const viewportHeight = 820;
const remoteKeys = new Set([
  "Enter", "Tab", "Backspace", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
  "Home", "End", "PageUp", "PageDown",
]);

function imagePoint(image, event) {
  if (!image.complete || !image.naturalWidth) return null;
  const rect = image.getBoundingClientRect();
  const scale = Math.min(rect.width / viewportWidth, rect.height / viewportHeight);
  if (!scale) return null;
  const x = (event.clientX - rect.left - (rect.width - viewportWidth * scale) / 2) / scale;
  const y = (event.clientY - rect.top - (rect.height - viewportHeight * scale) / 2) / scale;
  if (x < 0 || x >= viewportWidth || y < 0 || y >= viewportHeight) return null;
  return { x, y, scale };
}

export default function TaskViewport({ task, handoffId: pendingId, onPendingChange, streamActive }) {
  const image = useRef(null);
  const queue = useRef([]);
  const sending = useRef(false);
  const connection = useRef(null);
  const [error, setError] = useState("");
  const [streamStatus, setStreamStatus] = useState("idle");
  const [hasImage, setHasImage] = useState(false);
  const handoffId = streamActive && streamStatus === "live" && hasImage ? pendingId : null;
  const pending = task.pending_handoff;
  const marker = streamActive && streamStatus === "live" && hasImage && !pending?.resolved
    && !pending?.manual_input_received ? pending?.target_box : null;

  useEffect(() => {
    if (streamActive) {
      return connectScreenStream(task.id, image.current, setStreamStatus);
    }
    setStreamStatus("idle");
  }, [task.id, streamActive]);

  useEffect(() => {
    if (task.screenshot_b64 && streamStatus !== "live") {
      image.current.src = `data:image/jpeg;base64,${task.screenshot_b64}`;
    }
  }, [task.screenshot_b64, streamStatus]);

  // Keep displaying the same stream across handoffs, but expire every input
  // from the previous session before the user can interact with the next one.
  useLayoutEffect(() => {
    const controller = new AbortController();
    connection.current = controller;
    sending.current = false;
    setError("");
    if (!handoffId && document.activeElement === image.current) image.current.blur();
    return () => {
      controller.abort();
      queue.current.length = 0;
      onPendingChange(false);
    };
  }, [handoffId, onPendingChange]);

  const send = useCallback(async (event) => {
    const signal = connection.current?.signal;
    if (!handoffId || !signal || signal.aborted) return;
    const last = queue.current.at(-1);
    if (event.type === "wheel" && last?.type === "wheel" && last.x === event.x && last.y === event.y) {
      last.delta_x = Math.max(-1200, Math.min(1200, last.delta_x + event.delta_x));
      last.delta_y = Math.max(-1200, Math.min(1200, last.delta_y + event.delta_y));
    } else if (queue.current.length < 128) {
      queue.current.push(event);
    } else {
      setError("Input is arriving faster than the portal can accept it. Check your entry before continuing.");
      return;
    }
    if (sending.current) return;
    sending.current = true;
    onPendingChange(true);
    setError("");
    try {
      while (queue.current.length && !signal.aborted) {
        const input = queue.current.shift();
        await api.sendTaskInput(task.id, { handoff_id: handoffId, ...input }, signal);
      }
    } catch (err) {
      if (!signal.aborted) {
        queue.current.length = 0;
        setError(err.status === 409 ? err.message :
          "Input delivery was interrupted. Check the portal before continuing.");
      }
    } finally {
      if (!signal.aborted) {
        sending.current = false;
        onPendingChange(false);
      }
    }
  }, [handoffId, task.id, onPendingChange]);

  useEffect(() => {
    const element = image.current;
    if (!handoffId || !element) return;
    const onWheel = (event) => {
      if (event.ctrlKey || event.metaKey) return;
      const point = imagePoint(element, event);
      if (!point) return;
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 16 / point.scale :
        event.deltaMode === 2 ? viewportHeight : 1 / point.scale;
      send({
        type: "wheel", x: point.x, y: point.y,
        delta_x: Math.max(-1200, Math.min(1200, Math.round(event.deltaX * unit))),
        delta_y: Math.max(-1200, Math.min(1200, Math.round(event.deltaY * unit))),
      });
    };
    // React's delegated wheel listener is passive. Consume only the wheel
    // events that reached the displayed portal, leaving outer scrolling intact.
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, [handoffId, send]);

  const click = (event) => {
    if (!handoffId) return;
    const point = imagePoint(event.currentTarget, event);
    if (!point) return;
    event.currentTarget.focus({ preventScroll: true });
    send({ type: "click", x: point.x, y: point.y });
  };

  const keyDown = (event) => {
    if (!handoffId || !hasImage || event.ctrlKey || event.altKey || event.metaKey ||
        event.nativeEvent.isComposing || (event.shiftKey && event.key === "Tab")) return;
    if (event.key === "Escape") {
      event.currentTarget.blur();
      return;
    }
    if (Array.from(event.key).length !== 1 && !remoteKeys.has(event.key)) return;
    event.preventDefault();
    send({ type: "key", key: event.key });
  };

  return (
    <div className="flex h-full min-h-0 w-full flex-col">
      {handoffId && <p className="bg-slate-900 px-3 py-2 text-xs text-indigo-200">
        Click, scroll, or type in the portal. Press Esc to leave keyboard control.
      </p>}
      <div className="relative min-h-0 flex-1">
        {!hasImage && <p role="status" className="absolute inset-0 grid place-content-center px-4 text-xs text-slate-400">
          {streamActive ? "Waiting for the portal…" : "No portal image available."}
        </p>}
        <img ref={image} onLoad={!hasImage ? () => setHasImage(true) : undefined}
          alt={handoffId ? "Interactive portal during handoff" : "Live browser viewport"}
          tabIndex={handoffId ? 0 : undefined} draggable={false}
          onClick={click} onKeyDown={keyDown}
          className={`h-full w-full select-none object-contain focus-visible:outline focus-visible:-outline-offset-2 focus-visible:outline-indigo-400 ${hasImage ? "" : "opacity-0"}`} />
        {marker && <svg aria-hidden="true" viewBox="0 0 1200 820" preserveAspectRatio="xMidYMid meet"
          className="pointer-events-none absolute inset-0 h-full w-full">
          <rect x={marker.x} y={marker.y} width={marker.width} height={marker.height} rx="3"
            fill="none" stroke="#fbbf24" strokeWidth="3" vectorEffect="non-scaling-stroke" />
        </svg>}
      </div>
      {streamActive && streamStatus === "reconnecting" && <p role="status" className="bg-slate-900 px-3 py-1 text-xs text-amber-200">
        Reconnecting to the live view…
      </p>}
      {error && <p role="alert" className="bg-rose-950 px-3 py-2 text-xs text-rose-200">{error}</p>}
    </div>
  );
}
