(() => {
  if (window.__phoenixPocketBridgeInstalled) return;
  const NativeWebSocket = window.WebSocket;
  const isPocketMarketHost = host => /^(?:demo-)?api-[a-z0-9-]+\.po\.market$/.test(host);
  const notify = (method, value) => {
    try {
      const bridge = window.PhoenixPocketBridge;
      if (bridge && typeof bridge[method] === 'function') bridge[method](value);
    } catch (_) {}
  };
  let outboundDiagnostics = 0;
  const observedSockets = new WeakSet();
  function selectedContext(frame) {
    const result = {timeframeSeconds: 0};
    try {
      const start = frame.indexOf('[');
      if (start < 0) return result;
      const packet = JSON.parse(frame.slice(start));
      const visit = (value, depth) => {
        if (!value || typeof value !== 'object' || depth > 8) return;
        if (Array.isArray(value)) { value.slice(0, 80).forEach(item => visit(item, depth + 1)); return; }
        for (const [rawKey, item] of Object.entries(value)) {
          const key = rawKey.toLowerCase().replace(/[^a-z]/g, '');
          if (!result.timeframeSeconds && ['period','timeframe','timeframes','timeframesec','interval','intervalseconds'].includes(key)) {
            const label = typeof item === 'string' ? item.trim().toUpperCase() : '';
            const minute = /^(?:M(1|5|15|30)|(1|5|15|30)M)$/.exec(label);
            const hour = /^(?:H(1|4)|(1|4)H)$/.exec(label);
            const raw = minute ? Number(minute[1] || minute[2])
              : hour ? Number(hour[1] || hour[2])*60 : Number(item);
            const seconds = minute ? raw*60 : hour ? raw*60 : (Number.isFinite(raw) && raw < 60 ? raw*60 : raw);
            if ([60,300,900,1800,3600,14400,86400].includes(seconds)) result.timeframeSeconds = seconds;
          }
          visit(item, depth + 1);
        }
      };
      visit(packet, 0);
    } catch (_) {}
    return result;
  }
  const originalSend = NativeWebSocket.prototype.send;
  NativeWebSocket.prototype.send = function(data) {
    if (observedSockets.has(this) && typeof data === 'string') {
      outboundDiagnostics++;
      try {
        const start = data.indexOf('["');
        const end = start >= 0 ? data.indexOf(',', start) : -1;
        const eventName = start >= 0 ? data.slice(start + 2, end > start ? end : data.indexOf(']', start)).replace(/["']/g, '') : 'unclassified';
        const assets = Array.from(new Set((data.match(/[A-Z]{6}(?:_otc)?/gi) || []).map(v => v.toUpperCase()))).slice(0, 12);
        const context = selectedContext(data);
        if (outboundDiagnostics <= 30 || assets.length || context.timeframeSeconds) {
          notify('onSocketSend', JSON.stringify({event: eventName, assets: assets, timeframeSeconds: context.timeframeSeconds}));
        }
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
      if (isPocketMarketHost(host)) {
        observedSockets.add(socket);
        socket.addEventListener('open', () => notify('onSocketOpen', host));
        // Preserve WebSocket message order even when Blob conversion is asynchronous.
        let messageQueue = Promise.resolve();
        socket.addEventListener('message', event => {
          messageQueue = messageQueue.then(async () => {
            if (typeof event.data === 'string') {
              const context = selectedContext(event.data);
              if (context.timeframeSeconds) notify('onSocketSend', JSON.stringify({event:'inbound_context',assets:[],timeframeSeconds:context.timeframeSeconds}));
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