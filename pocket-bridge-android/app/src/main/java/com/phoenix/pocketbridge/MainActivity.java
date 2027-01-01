package com.phoenix.pocketbridge;

import android.annotation.SuppressLint;
import android.app.Activity;
import android.graphics.Color;
import android.util.Base64;
import android.os.Bundle;
import android.view.Gravity;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.TextView;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.Set;

public class MainActivity extends Activity {
    private static final String HOME = "https://m.pocketoption.com/";
    private WebView web;
    private TextView status;
    private Store store;
    private ApiServer api;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store = new Store();
        api = new ApiServer(store);
        api.start();

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setBackgroundColor(Color.rgb(10, 18, 34));

        TextView title = new TextView(this);
        title.setText("PHOENIX POCKET BRIDGE");
        title.setTextColor(Color.WHITE);
        title.setTextSize(18);
        title.setTypeface(null, 1);
        title.setPadding(16, 12, 16, 4);
        root.addView(title);

        status = new TextView(this);
        status.setText("Open Pocket Option DEMO and sign in normally.");
        status.setTextColor(Color.rgb(180, 200, 225));
        status.setTextSize(12);
        status.setPadding(16, 4, 16, 4);
        root.addView(status);

        TextView apiInfo = new TextView(this);
        apiInfo.setText("Local PHOENIX API: http://127.0.0.1:8765/health");
        apiInfo.setTextColor(Color.rgb(85, 215, 165));
        apiInfo.setTextSize(12);
        apiInfo.setPadding(16, 2, 16, 8);
        root.addView(apiInfo);

        LinearLayout actions = new LinearLayout(this);
        Button reload = new Button(this);
        reload.setText("Reload Pocket Option");
        reload.setOnClickListener(v -> web.loadUrl(HOME));
        actions.addView(reload, new LinearLayout.LayoutParams(0, -2, 1));
        Button refresh = new Button(this);
        refresh.setText("Refresh status");
        refresh.setOnClickListener(v -> refreshStatus());
        actions.addView(refresh, new LinearLayout.LayoutParams(0, -2, 1));
        root.addView(actions);

        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.addJavascriptInterface(new JsBridge(store, this), "PhoenixPocketBridge");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView view, String url) {
                status.setText("Pocket Option loaded. Sign in to DEMO and open EUR/USD OTC.");
                refreshStatus();
            }
        });

        if (WebViewFeature.isFeatureSupported(WebViewFeature.DOCUMENT_START_SCRIPT)) {
            try {
                String hook = readAsset("bridge-hook.js");
                Set<String> origins = new HashSet<>();
                origins.add("https://m.pocketoption.com");
                origins.add("https://*.pocketoption.com");
                WebViewCompat.addDocumentStartJavaScript(web, hook, origins);
                store.hookSupported = true;
            } catch (Exception e) { store.hookSupported = false; }
        }
        root.addView(web, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);
        web.loadUrl(HOME);
    }

    private String readAsset(String name) throws Exception {
        java.io.InputStream in = getAssets().open(name);
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] b = new byte[4096]; int n;
        while ((n = in.read(b)) > 0) out.write(b, 0, n);
        in.close();
        return out.toString("UTF-8");
    }

    private void refreshStatus() {
        if (status == null || store == null) return;
        JSONObject h = store.health();
        status.setText("WebSocket: " + (h.optBoolean("websocketSeen") ? "SEEN" : "waiting")
            + " · Auth: " + (h.optBoolean("authenticated") ? "confirmed" : "not confirmed")
            + " · OTC stream events: " + h.optInt("streamEventCount"));
    }

    @Override public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }

    @Override protected void onDestroy() {
        if (api != null) api.stop();
        if (web != null) web.destroy();
        super.onDestroy();
    }

    public static class JsBridge {
        private final Store store; private final MainActivity activity;
        JsBridge(Store s, MainActivity a) { store = s; activity = a; }
        @JavascriptInterface public void onHookInstalled(String origin) { store.hookInstalled = true; activity.runOnUiThread(activity::refreshStatus); }
        @JavascriptInterface public void onSocketOpen(String host) { store.socketOpen(host); activity.runOnUiThread(activity::refreshStatus); }
        @JavascriptInterface public void onSocketClose(String value) { String[] p = value.split("\\|", 2); if (p.length == 2) store.socketClose(p[0], p[1]); activity.runOnUiThread(activity::refreshStatus); }
        @JavascriptInterface public void onSocketError(String value) { String[] p = value.split("\\|", 2); if (p.length == 2) store.addMeta("socket_error", p[0] + ":" + p[1]); }
        @JavascriptInterface public void onBinaryError(String value) { store.addMeta("binary_error", value); }
        @JavascriptInterface public void onTextFrame(String value) { int at = value.indexOf('|'); if (at > 0) store.acceptText(value.substring(at + 1)); activity.runOnUiThread(activity::refreshStatus); }
        @JavascriptInterface public void onBinaryFrame(String value) { int at = value.indexOf('|'); if (at > 0) store.acceptBinary(value.substring(at + 1)); }
    }

    static class Store {
        private final ArrayDeque<JSONObject> events = new ArrayDeque<>();
        private long id = 1, lastFrameAt;
        private String host = "";
        private boolean websocketSeen, websocketConnected, authenticated, hookSupported, hookInstalled;
        private int streamEventCount, textFrameCount, binaryFrameCount;
        private JSONObject latest;
        private String pendingBinaryEvent = "";

        private JSONObject one(String key, Object value) {
            JSONObject j = new JSONObject();
            try { j.put(key, value); } catch (JSONException ignored) {}
            return j;
        }
        synchronized void add(String type, JSONObject data) {
            JSONObject j = new JSONObject();
            try { j.put("id", id++).put("type", type).put("receivedAt", System.currentTimeMillis()).put("data", data); }
            catch (JSONException ignored) { return; }
            events.addLast(j);
            while (events.size() > 40) events.removeFirst();
        }
        synchronized void addMeta(String type, String value) { add(type, one("value", value)); }
        synchronized void socketOpen(String value) { host = value; websocketSeen = true; websocketConnected = true; addMeta("socket_open", value); }
        synchronized void socketClose(String socketHost, String code) { if ("demo-api-eu.po.market".equals(socketHost)) websocketConnected = false; addMeta("socket_close", socketHost + ":" + code); }

        synchronized void acceptText(String frame) {
            lastFrameAt = System.currentTimeMillis(); textFrameCount++;
            if (frame == null || frame.length() > 250000) return;
            if (frame.startsWith("45")) {
                int jsonStart = frame.indexOf('[');
                if (jsonStart >= 0) {
                    try {
                        JSONArray packet = new JSONArray(frame.substring(jsonStart));
                        pendingBinaryEvent = packet.optString(0, "");
                        addMeta("binary_header", pendingBinaryEvent);
                    } catch (Exception ignored) { pendingBinaryEvent = ""; }
                }
                return;
            }
            if (!frame.startsWith("42")) return;
            try {
                JSONArray packet = new JSONArray(frame.substring(2));
                String event = packet.optString(0, "");
                if ("successauth".equals(event)) {
                    authenticated = true; add("auth_confirmed", new JSONObject());
                } else if ("updateStream".equals(event) || "updateHistoryNewFast".equals(event)) {
                    streamEventCount++;
                    latest = one("event", event);
                    latest.put("packet", packet);
                    add(event, one("packet", packet));
                } else if ("updateAssets".equals(event)) {
                    add("asset_catalogue_seen", new JSONObject());
                }
            } catch (Exception ignored) {}
        }
        synchronized void acceptBinary(String base64) {
            lastFrameAt = System.currentTimeMillis(); binaryFrameCount++;
            if (base64 == null || base64.isEmpty()) return;
            try {
                byte[] decoded = Base64.decode(base64, Base64.DEFAULT);
                String json = new String(decoded, StandardCharsets.UTF_8);
                JSONArray payload = new JSONArray(json);
                if ("updateStream".equals(pendingBinaryEvent) && payload.length() > 0) {
                    JSONArray tick = payload.optJSONArray(0);
                    if (tick != null && tick.length() >= 3) {
                        String symbol = tick.optString(0, "");
                        double serverTimestamp = tick.optDouble(1, 0);
                        double price = tick.optDouble(2, Double.NaN);
                        if ("EURUSD_otc".equalsIgnoreCase(symbol) && !Double.isNaN(price) && price > 0) {
                            latest = new JSONObject();
                            latest.put("symbol", symbol);
                            latest.put("timestamp", serverTimestamp);
                            latest.put("price", price);
                            latest.put("receivedAt", System.currentTimeMillis());
                            latest.put("source", "Pocket Option DEMO WebSocket");
                            streamEventCount++;
                            add("price_tick", latest);
                        }
                    }
                } else {
                    addMeta("binary_payload", pendingBinaryEvent + ":" + json);
                }
            } catch (Exception e) {
                addMeta("binary_decode_error", e.getClass().getSimpleName());
            } finally {
                pendingBinaryEvent = "";
            }
        }
        synchronized JSONObject health() {
            JSONObject j = new JSONObject();
            try {
                j.put("ok", true).put("app", "PHOENIX POCKET BRIDGE")
                 .put("hookSupported", hookSupported).put("hookInstalled", hookInstalled)
                 .put("websocketSeen", websocketSeen).put("websocketConnected", websocketConnected)
                 .put("websocketHost", host).put("authenticated", authenticated)
                 .put("streamEventCount", streamEventCount).put("textFrameCount", textFrameCount)
                 .put("binaryFrameCount", binaryFrameCount).put("lastFrameAt", lastFrameAt);
            } catch (JSONException ignored) {}
            return j;
        }
        synchronized JSONObject latest() {
            JSONObject j = new JSONObject();
            try { j.put("ok", latest != null).put("latest", latest == null ? JSONObject.NULL : latest).put("health", health()); }
            catch (JSONException ignored) {}
            return j;
        }
        synchronized JSONArray events(long after) {
            JSONArray a = new JSONArray();
            for (JSONObject e : events) if (e.optLong("id") > after) a.put(e);
            return a;
        }
    }

    static class ApiServer {
        private final Store store; private volatile boolean running; private ServerSocket server;
        ApiServer(Store s) { store = s; }
        void start() {
            running = true;
            new Thread(() -> {
                try {
                    server = new ServerSocket(8765, 16, InetAddress.getByName("127.0.0.1"));
                    while (running) {
                        Socket client = server.accept();
                        new Thread(() -> handle(client)).start();
                    }
                } catch (Exception ignored) {}
            }, "phoenix-pocket-local-api").start();
        }
        void stop() {
            running = false;
            try { if (server != null) server.close(); } catch (Exception ignored) {}
        }
        private void handle(Socket socket) {
            try (Socket s = socket;
                 BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), StandardCharsets.UTF_8));
                 OutputStream out = s.getOutputStream()) {
                String request = in.readLine();
                if (request == null) return;
                while (true) { String line = in.readLine(); if (line == null || line.isEmpty()) break; }
                String path = request.split(" ")[1];
                JSONObject body;
                if (path.startsWith("/health")) body = store.health();
                else if (path.startsWith("/latest")) body = store.latest();
                else if (path.startsWith("/events")) {
                    long after = 0; int at = path.indexOf("after=");
                    if (at >= 0) try { after = Long.parseLong(path.substring(at + 6).split("&")[0]); } catch (Exception ignored) {}
                    body = new JSONObject().put("events", store.events(after)).put("health", store.health());
                } else body = new JSONObject().put("name", "PHOENIX POCKET BRIDGE")
                    .put("endpoints", new JSONArray().put("/health").put("/latest").put("/events?after=0"));
                byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
                String headers = "HTTP/1.1 200 OK\r\nContent-Type: application/json; charset=utf-8\r\n"
                    + "Access-Control-Allow-Origin: *\r\nCache-Control: no-store\r\nConnection: close\r\n"
                    + "Content-Length: " + bytes.length + "\r\n\r\n";
                out.write(headers.getBytes(StandardCharsets.UTF_8)); out.write(bytes); out.flush();
            } catch (Exception ignored) {}
        }
    }
}
