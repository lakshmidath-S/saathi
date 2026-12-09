import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "../api";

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

export default function TaskViewport({ task, handoffId, onPendingChange }) {
  const image = useRef(null);
  const queue = useRef([]);
  const sending = useRef(false);
  const connection = useRef(null);
  const [error, setError] = useState("");

  // The parent keys this component by task and handoff. Expire its queue as
  // soon as control changes, even if the same portal is still visible.
  useLayoutEffect(() => {
    const controller = new AbortController();
    connection.current = controller;
    return () => {
      controller.abort();
      queue.current.length = 0;
      onPendingChange(false);
    };
  }, [onPendingChange]);

  const send = useCallback(async (event) => {
    const signal = connection.current?.signal;
    if (!handoffId || !signal || signal.aborted) return;
    const last = queue.current.at(-1);
    if (event.type === "wheel" && last?.type === "wheel" && last.x === event.x && last.y === event.y) {
      last.delta_x = Math.max(-1200, Math.min(1200, last.delta_x + event.delta_x));
      last.delta_y = Math.max(-1200, Math.min(1200, last.delta_y + event.delta_y));
    } else {
      queue.current.push(event);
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
      queue.current.length = 0;
      if (!signal.aborted) {
        setError(err.status === 409 ? err.message :
          "Input delivery was interrupted. Check the portal before continuing.");
      }
    } finally {
      sending.current = false;
      if (!signal.aborted) onPendingChange(false);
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
    if (!handoffId || event.ctrlKey || event.altKey || event.metaKey ||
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
      <div className="min-h-0 flex-1">
        <img ref={image} src={`data:image/jpeg;base64,${task.screenshot_b64}`}
          alt={handoffId ? "Interactive portal during handoff" : "Live browser viewport"}
          tabIndex={handoffId ? 0 : undefined} draggable={false}
          onClick={click} onKeyDown={keyDown}
          className="h-full w-full select-none object-contain focus-visible:outline focus-visible:-outline-offset-2 focus-visible:outline-indigo-400" />
      </div>
      {error && <p role="alert" className="bg-rose-950 px-3 py-2 text-xs text-rose-200">{error}</p>}
    </div>
  );
}
