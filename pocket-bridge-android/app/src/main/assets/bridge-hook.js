(() => {
  if (window.__phoenixPocketBridgeInstalled) return;
  const NativeWebSocket = window.WebSocket;
  const ALLOWED = 'demo-api-eu.po.market';
  const notify = (method, value) => {
    try {
      const bridge = window.PhoenixPocketBridge;
      if (bridge && typeof bridge[method] === 'function') bridge[method](value);
    } catch (_) {}
  };
  function WrappedWebSocket(url, protocols) {
    const socket = protocols === undefined ? new NativeWebSocket(url) : new NativeWebSocket(url, protocols);
    try {
      const parsed = new URL(String(url), location.href);
      const host = parsed.hostname.toLowerCase();
      notify('onSocketConnecting', host);
      if (host === ALLOWED) {
        socket.addEventListener('open', () => notify('onSocketOpen', host));
        // Preserve WebSocket message order even when Blob conversion is asynchronous.
        let messageQueue = Promise.resolve();
        socket.addEventListener('message', event => {
          messageQueue = messageQueue.then(async () => {
            if (typeof event.data === 'string') {
              notify('onTextFrame', host + '|' + event.data);
              return;
            }
            let buffer = null;
            if (event.data instanceof Blob) buffer = await event.data.arrayBuffer();
            else if (event.data instanceof ArrayBuffer) buffer = event.data;
            else if (ArrayBuffer.isView(event.data)) buffer = event.data.buffer.slice(event.data.byteOffset, event.data.byteOffset + event.data.byteLength);
            if (buffer) {
              const bytes = new Uint8Array(buffer);
              let binary = '';
              for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
              notify('onBinaryFrame', host + '|' + btoa(binary));
            }
          }).catch(() => notify('onBinaryError', 'binary-frame-processing-failed'));
        });
        socket.addEventListener('close', event => notify('onSocketClose', host + '|' + String(event.code)));
        socket.addEventListener('error', () => notify('onSocketError', host + '|websocket-error'));
      }
    } catch (_) {}
    return socket;
  }
  WrappedWebSocket.prototype = NativeWebSocket.prototype;
  Object.setPrototypeOf(WrappedWebSocket, NativeWebSocket);
  Object.defineProperty(window, 'WebSocket', { value: WrappedWebSocket, configurable: true, writable: true });
  window.__phoenixPocketBridgeInstalled = true;
  notify('onHookInstalled', location.origin);
})();