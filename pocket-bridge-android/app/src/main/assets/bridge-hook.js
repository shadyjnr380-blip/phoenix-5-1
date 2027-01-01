(() => {
  if (window.__phoenixPocketBridgeInstalled) return;
  const NativeWebSocket = window.WebSocket;
  const notify = (method, value) => {
    try {
      const bridge = window.PhoenixPocketBridge;
      if (bridge && typeof bridge[method] === 'function') bridge[method](value);
    } catch (_) {}
  };
  function WrappedWebSocket(url, protocols) {
    const socket = protocols === undefined
      ? new NativeWebSocket(url)
      : new NativeWebSocket(url, protocols);
    try {
      const parsed = new URL(String(url), location.href);
      if (parsed.host === 'demo-api-eu.po.market') {
        notify('onSocketOpen', parsed.host);
        socket.addEventListener('message', event => {
          if (typeof event.data === 'string') notify('onTextFrame', parsed.host + '|' + event.data);
          else if (event.data instanceof Blob) {
            event.data.arrayBuffer().then(buffer => {
              const bytes = new Uint8Array(buffer);
              let binary = '';
              for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
              notify('onBinaryFrame', parsed.host + '|' + btoa(binary));
            }).catch(() => notify('onBinaryError', 'blob-read-failed'));
          } else if (event.data instanceof ArrayBuffer) {
            const bytes = new Uint8Array(event.data);
            let binary = '';
            for (let i = 0; i < bytes.length; i++) binary += String.fromCharCode(bytes[i]);
            notify('onBinaryFrame', parsed.host + '|' + btoa(binary));
          }
        });
        socket.addEventListener('close', event => notify('onSocketClose', parsed.host + '|' + String(event.code)));
        socket.addEventListener('error', () => notify('onSocketError', parsed.host + '|websocket-error'));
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
