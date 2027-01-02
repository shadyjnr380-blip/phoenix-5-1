(() => {
  if (window.__phoenixPocketBridgeInstalled) return;
  const NativeWebSocket = window.WebSocket;
  const isPocketHost = host => host === 'po.market' || host.endsWith('.po.market') || host === 'pocketoption.com' || host.endsWith('.pocketoption.com');
  const notify = (method, value) => {
    try {
      const bridge = window.PhoenixPocketBridge;
      if (bridge && typeof bridge[method] === 'function') bridge[method](value);
    } catch (_) {}
  };
  let outboundDiagnostics = 0;
  const observedSockets = new WeakSet();
  const originalSend = NativeWebSocket.prototype.send;
  NativeWebSocket.prototype.send = function(data) {
    if (observedSockets.has(this) && outboundDiagnostics < 30 && typeof data === 'string') {
      outboundDiagnostics++;
      try {
        const start = data.indexOf('["');
        const end = start >= 0 ? data.indexOf(',', start) : -1;
        const eventName = start >= 0 ? data.slice(start + 2, end > start ? end : data.indexOf(']', start)).replace(/["']/g, '') : 'unclassified';
        const assets = Array.from(new Set((data.match(/EURUSD(?:_otc|-OTC)?|[A-Z]{3,8}_otc/g) || []))).slice(0, 8);
        notify('onSocketSend', JSON.stringify({event: eventName, assets: assets}));
      } catch (_) {}
    }
    return originalSend.apply(this, arguments);
  };
  function WrappedWebSocket(url, protocols) {
    const socket = protocols === undefined ? new NativeWebSocket(url) : new NativeWebSocket(url, protocols);
    try {
      const parsed = new URL(String(url), location.href);
      const host = parsed.hostname.toLowerCase();
      notify('onSocketConnecting', host);
      if (isPocketHost(host)) {
        observedSockets.add(socket);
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