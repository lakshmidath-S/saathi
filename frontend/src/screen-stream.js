// Decode at most one frame at a time. A slow display only retains the newest
// waiting frame, so it can catch up without replaying old portal states.
export function connectScreenStream(taskId, image, onStatus) {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${protocol}//${window.location.host}/ws/tasks/${encodeURIComponent(taskId)}/screen`;
  const decoder = new Image();
  let socket, retryTimer, displayedUrl, decodingUrl, decodingSocket, latestFrame;
  let closed = false;
  let status;
  let retryMs = 500;

  function report(next) {
    if (status !== next && !closed) onStatus(next);
    status = next;
  }

  function decodeLatest() {
    if (!decodingUrl && latestFrame && !closed) {
      decodingUrl = URL.createObjectURL(latestFrame);
      decodingSocket = socket;
      latestFrame = null;
      decoder.src = decodingUrl;
    }
  }

  decoder.onload = () => {
    if (closed) return;
    if (displayedUrl) URL.revokeObjectURL(displayedUrl);
    displayedUrl = decodingUrl;
    decodingUrl = null;
    image.src = displayedUrl;
    if (decodingSocket === socket && socket.readyState === WebSocket.OPEN) {
      report("live");
      socket.send("next");
    }
    decodeLatest();
  };
  decoder.onerror = () => {
    if (decodingUrl) URL.revokeObjectURL(decodingUrl);
    decodingUrl = null;
    if (decodingSocket === socket && socket.readyState === WebSocket.OPEN) socket.send("next");
    decodeLatest();
  };

  function connect() {
    if (closed) return;
    socket = new WebSocket(url);
    socket.binaryType = "blob";
    socket.onmessage = ({ data }) => {
      if (closed || !(data instanceof Blob) || !data.size) return;
      retryMs = 500;
      latestFrame = data.type === "image/jpeg" ? data : data.slice(0, data.size, "image/jpeg");
      decodeLatest();
    };
    socket.onclose = ({ code }) => {
      if (closed) return;
      latestFrame = null;
      if (code === 1000 || code === 1008) {
        report("ended");
        return;
      }
      report("reconnecting");
      retryTimer = setTimeout(connect, retryMs);
      retryMs = Math.min(retryMs * 2, 8000);
    };
  }

  report("connecting");
  connect();
  return () => {
    closed = true;
    clearTimeout(retryTimer);
    socket?.close();
    decoder.onload = decoder.onerror = null;
    decoder.removeAttribute("src");
    if (displayedUrl) URL.revokeObjectURL(displayedUrl);
    if (decodingUrl) URL.revokeObjectURL(decodingUrl);
    latestFrame = null;
  };
}
