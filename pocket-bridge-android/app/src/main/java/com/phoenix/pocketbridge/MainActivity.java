package com.phoenix.pocketbridge;

import android.annotation.SuppressLint;
import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.text.InputType;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.util.Base64;
import android.os.Bundle;
import android.os.Build;
import android.view.Gravity;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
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
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.Set;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

public class MainActivity extends Activity {
    private static final String HOME = "https://m.pocketoption.com/";
    private static final String CLOUD_API = "https://phoenix-3-0-pro-development.up.railway.app";
    private static final String FEED_CONTEXT = "phoenix3-feed-ingest-v1";
    private WebView web;
    private TextView status;
    private Store store;
    private ApiServer api;
    private TextView cloudStatus;
    private SharedPreferences preferences;
    private ScheduledExecutorService relayExecutor;
    private volatile long lastRelayedId = 0;

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        store = new Store();
        preferences = getSharedPreferences("phoenix30pro_bridge", MODE_PRIVATE);
        api = new ApiServer(store);
        api.start();

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);
        root.setPadding(0, 6, 0, 0);
        root.setBackgroundColor(Color.rgb(10, 18, 34));
        getWindow().setStatusBarColor(Color.rgb(10, 18, 34));
        getWindow().setNavigationBarColor(Color.rgb(7, 13, 25));
        if (Build.VERSION.SDK_INT >= 23) getWindow().getDecorView().setSystemUiVisibility(0);

        TextView title = new TextView(this);
        title.setText("PHOENIX 3.0 PRO • POCKET BRIDGE");
        title.setTextColor(Color.WHITE);
        title.setTextSize(18);
        title.setTypeface(null, 1);
        title.setPadding(16, 12, 16, 4);
        root.addView(title);

        status = new TextView(this);
        status.setText("Open Pocket Option and sign in to DEMO or LIVE normally.");
        status.setTextColor(Color.rgb(180, 200, 225));
        status.setTextSize(12);
        status.setPadding(16, 4, 16, 4);
        root.addView(status);

        cloudStatus = new TextView(this);
        cloudStatus.setText("Cloud relay: " + (preferences.contains("feed_key") ? "starting…" : "not connected — tap Connect cloud"));
        cloudStatus.setTextColor(Color.rgb(85, 215, 165));
        cloudStatus.setTextSize(12);
        cloudStatus.setPadding(16, 4, 16, 4);
        root.addView(cloudStatus);

        TextView apiInfo = new TextView(this);
        apiInfo.setText("Local PHOENIX API: http://127.0.0.1:8765/health");
        apiInfo.setTextColor(Color.rgb(85, 215, 165));
        apiInfo.setTextSize(12);
        apiInfo.setPadding(16, 2, 16, 8);
        root.addView(apiInfo);

        LinearLayout actions = new LinearLayout(this);
        Button reload = actionButton("Reload Pocket Option", Color.rgb(31, 67, 108));
        reload.setOnClickListener(v -> web.loadUrl(HOME));
        actions.addView(reload, new LinearLayout.LayoutParams(0, -2, 1));
        Button refresh = actionButton("Refresh status", Color.rgb(31, 67, 108));
        refresh.setOnClickListener(v -> refreshStatus());
        actions.addView(refresh, new LinearLayout.LayoutParams(0, -2, 1));
        Button connectCloud = actionButton("Connect cloud", Color.rgb(12, 105, 88));
        connectCloud.setOnClickListener(v -> promptCloudKey());
        actions.addView(connectCloud, new LinearLayout.LayoutParams(0, -2, 1));
        Button stopCloud = actionButton("Stop relay", Color.rgb(105, 48, 61));
        stopCloud.setOnClickListener(v -> stopRelay());
        actions.addView(stopCloud, new LinearLayout.LayoutParams(0, -2, 1));
        root.addView(actions);

        web = new WebView(this);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.addJavascriptInterface(new JsBridge(store, this), "PhoenixPocketBridge");
        web.setWebChromeClient(new WebChromeClient());
        web.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView view, String url) {
                status.setText("Pocket Option loaded. Select your market, account mode and candle timeframe.");
                try {
                    String hook = readAsset("bridge-hook.js");
                    view.evaluateJavascript(hook, ignored -> {});
                } catch (Exception ignored) {}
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
        // Keep the signed-in Pocket Option WebView session when Android recreates
        // this Activity after a background/rotation transition.
        boolean restored = false;
        if (state != null) {
            try { restored = web.restoreState(state) != null; }
            catch (Exception ignored) { restored = false; }
        }
        if (!restored) web.loadUrl(HOME);
        if (preferences.contains("feed_key")) startRelay();
    }

    @Override protected void onSaveInstanceState(Bundle outState) {
        if (web != null) {
            try { web.saveState(outState); } catch (Exception ignored) {}
        }
        super.onSaveInstanceState(outState);
    }

    @Override protected void onPause() {
        // Do not pause WebView JavaScript timers: the foreground relay service
        // keeps the authenticated market socket active while the user backgrounds
        // the Bridge. The OS may still terminate the process under extreme pressure.
        super.onPause();
    }

    @Override protected void onResume() {
        super.onResume();
        if (web != null) web.onResume();
    }

    private String readAsset(String name) throws Exception {
        java.io.InputStream in = getAssets().open(name);
        java.io.ByteArrayOutputStream out = new java.io.ByteArrayOutputStream();
        byte[] b = new byte[4096]; int n;
        while ((n = in.read(b)) > 0) out.write(b, 0, n);
        in.close();
        return out.toString("UTF-8");
    }

    private void promptCloudKey() {
        EditText input = new EditText(this);
        input.setSingleLine(true);
        input.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        input.setHint("Existing PHOENIX dashboard access key");
        new AlertDialog.Builder(this)
            .setTitle("Secure PHOENIX cloud relay")
            .setMessage("Enter the same private access key used by the PHOENIX dashboard. The app derives and stores a feed-only key; it does not save the key you type.")
            .setView(input)
            .setPositiveButton("Connect", (dialog, which) -> {
                String controlKey = input.getText().toString().trim();
                try {
                    if (controlKey.length() < 24) throw new IllegalArgumentException("Access key is too short.");
                    String derived = deriveFeedKey(controlKey);
                    preferences.edit().putString("feed_key", derived).apply();
                    input.getText().clear();
                    lastRelayedId = 0;
                    cloudStatus.setText("Cloud relay: secure key saved; waiting for authenticated Pocket Option stream…");
                    requestNotificationPermissionIfNeeded();
                    startRelay();
                } catch (Exception e) {
                    cloudStatus.setText("Cloud relay setup failed: " + e.getMessage());
                }
            })
            .setNegativeButton("Cancel", null)
            .show();
    }

    private String deriveFeedKey(String controlKey) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(controlKey.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        byte[] bytes = mac.doFinal(FEED_CONTEXT.getBytes(StandardCharsets.UTF_8));
        StringBuilder hex = new StringBuilder();
        for (byte b : bytes) hex.append(String.format(java.util.Locale.US, "%02x", b & 0xff));
        return hex.toString();
    }

    private void requestNotificationPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 3011);
        }
    }

    private synchronized void startRelay() {
        Intent keepAlive = new Intent(this, BridgeKeepAliveService.class);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) startForegroundService(keepAlive);
        else startService(keepAlive);
        if (relayExecutor != null && !relayExecutor.isShutdown()) return;
        relayExecutor = Executors.newSingleThreadScheduledExecutor();
        relayExecutor.scheduleWithFixedDelay(this::relayBatch, 0, 2, TimeUnit.SECONDS);
    }

    private synchronized void stopRelay() {
        if (relayExecutor != null) {
            relayExecutor.shutdownNow();
            relayExecutor = null;
        }
        stopService(new Intent(this, BridgeKeepAliveService.class));
        if (cloudStatus != null) cloudStatus.setText("Cloud relay stopped. Tap Connect cloud to resume.");
    }

    private void relayBatch() {
        String feedKey = preferences.getString("feed_key", "");
        if (feedKey == null || feedKey.isEmpty()) return;
        JSONObject health = store.health();
        try {
            JSONObject diagnostic = new JSONObject(health.toString());
            diagnostic.put("symbol", health.optString("latestSymbol", ""));
            diagnostic.put("accountMode", health.optString("accountMode", "UNKNOWN"));
            diagnostic.put("timeframeSeconds", health.optInt("selectedTimeframeSeconds", 0));
            diagnostic.put("diagnosticDetail", "frames=" + health.optInt("textFrameCount") + "/" + health.optInt("binaryFrameCount")
                + "; namespace=" + health.optString("lastParserNamespace", "/")
                + "; parser_event=" + health.optString("lastParserEvent", "none"));
            HttpURLConnection diag = (HttpURLConnection) new URL(CLOUD_API + "/api/feed/diagnostic").openConnection();
            diag.setRequestMethod("POST");
            diag.setConnectTimeout(5000);
            diag.setReadTimeout(5000);
            diag.setDoOutput(true);
            diag.setRequestProperty("Content-Type", "application/json");
            diag.setRequestProperty("X-Feed-Key", feedKey);
            byte[] diagBody = diagnostic.toString().getBytes(StandardCharsets.UTF_8);
            diag.setFixedLengthStreamingMode(diagBody.length);
            try (OutputStream out = diag.getOutputStream()) { out.write(diagBody); }
            int diagCode = diag.getResponseCode();
            diag.disconnect();
            if (diagCode != 200) {
                runOnUiThread(() -> cloudStatus.setText("Cloud diagnostics relay HTTP " + diagCode));
                return;
            }
        } catch (Exception diagnosticError) {
            runOnUiThread(() -> cloudStatus.setText("Cloud diagnostics retrying · " + diagnosticError.getClass().getSimpleName()));
            return;
        }
        String selectedSymbol = health.optString("latestSymbol", "").trim().toUpperCase(java.util.Locale.US);
        String accountMode = health.optString("accountMode", "UNKNOWN").trim().toUpperCase(java.util.Locale.US);
        String socketHost = health.optString("websocketHost", "").toLowerCase(java.util.Locale.US);
        boolean supportedHost = socketHost.endsWith(".po.market") || socketHost.equals("po.market")
                || socketHost.endsWith(".pocketoption.com") || socketHost.equals("pocketoption.com");
        if (!health.optBoolean("authenticated") || !health.optBoolean("websocketConnected")
                || !supportedHost || !selectedSymbol.matches("[A-Z]{6}(_OTC)?")
                || !("DEMO".equals(accountMode) || "LIVE".equals(accountMode))) {
            String detail = !health.optBoolean("hookInstalled") ? "WebSocket hook not installed"
                : !health.optBoolean("websocketSeen") ? "Waiting for Pocket Option market socket"
                : !health.optBoolean("websocketConnected") ? "Pocket Option socket is not open"
                : !supportedHost ? "Unverified Pocket Option socket host: " + health.optString("websocketHost")
                : !selectedSymbol.matches("[A-Z]{6}(_OTC)?") ? "Waiting for selected market identification"
                : !("DEMO".equals(accountMode) || "LIVE".equals(accountMode)) ? "Waiting for verified DEMO/LIVE account mode"
                : "Waiting for Pocket Option success-auth confirmation";
            runOnUiThread(() -> cloudStatus.setText("Cloud relay: " + detail + " · diagnostics sent"));
            return;
        }
        JSONArray events = store.events(lastRelayedId);
        JSONArray ticks = new JSONArray();
        JSONArray history = new JSONArray();
        long maxId = lastRelayedId;
        try {
            for (int i = 0; i < events.length(); i++) {
                JSONObject event = events.getJSONObject(i);
                maxId = Math.max(maxId, event.optLong("id", maxId));
                if ("price_tick".equals(event.optString("type"))) {
                    JSONObject data = event.optJSONObject("data");
                    if (data == null || !selectedSymbol.equalsIgnoreCase(data.optString("symbol"))
                            || !accountMode.equalsIgnoreCase(data.optString("accountMode"))) continue;
                    JSONObject tick = new JSONObject();
                    tick.put("symbol", selectedSymbol);
                    tick.put("timestamp", data.optDouble("timestamp"));
                    tick.put("price", data.optDouble("price"));
                    ticks.put(tick);
                } else if ("history_candles".equals(event.optString("type"))) {
                    JSONObject data = event.optJSONObject("data");
                    if (data != null && selectedSymbol.equalsIgnoreCase(data.optString("symbol"))
                            && accountMode.equalsIgnoreCase(data.optString("accountMode")) && history.length() < 8) history.put(data);
                }
            }
            JSONObject payload = new JSONObject();
            payload.put("symbol", selectedSymbol);
            payload.put("account_mode", accountMode);
            payload.put("timeframe_s", health.optInt("selectedTimeframeSeconds", 0));
            payload.put("source", "Pocket Option " + accountMode + " " + selectedSymbol);
            payload.put("websocket_host", health.optString("websocketHost"));
            payload.put("authenticated", health.optBoolean("authenticated"));
            payload.put("websocket_connected", health.optBoolean("websocketConnected"));
            payload.put("ticks", ticks);
        payload.put("history", history);

            HttpURLConnection connection = (HttpURLConnection) new URL(CLOUD_API + "/api/feed/ingest").openConnection();
            connection.setRequestMethod("POST");
            connection.setConnectTimeout(8000);
            connection.setReadTimeout(8000);
            connection.setDoOutput(true);
            connection.setRequestProperty("Content-Type", "application/json");
            connection.setRequestProperty("X-Feed-Key", feedKey);
            byte[] body = payload.toString().getBytes(StandardCharsets.UTF_8);
            connection.setFixedLengthStreamingMode(body.length);
            try (OutputStream out = connection.getOutputStream()) { out.write(body); }
            int code = connection.getResponseCode();
            if (code == 200) {
                String responseText;
                try (BufferedReader reader = new BufferedReader(new InputStreamReader(connection.getInputStream(), StandardCharsets.UTF_8))) {
                    StringBuilder sb = new StringBuilder(); String line;
                    while ((line = reader.readLine()) != null) sb.append(line);
                    responseText = sb.toString();
                }
                JSONObject response = new JSONObject(responseText);
                lastRelayedId = maxId;
                int accepted = response.optInt("accepted", 0);
                int acceptedHistory = response.optInt("accepted_history", 0);
                boolean cloudAccepted = response.optBoolean("ok") && response.optJSONObject("feed") != null
                        && (accepted > 0 || acceptedHistory > 0);
                String result = cloudAccepted ? "Cloud relay: accepted " + selectedSymbol + " " + accountMode
                    + " · ticks " + accepted + " · candles " + acceptedHistory
                    : "Cloud relay: connected to API, waiting for fresh accepted market data";
                runOnUiThread(() -> cloudStatus.setText(result));
            } else if (code == 401) {
                runOnUiThread(() -> cloudStatus.setText("Cloud relay key rejected. Tap Connect cloud to re-enter your key."));
            } else {
                runOnUiThread(() -> cloudStatus.setText("Cloud relay HTTP " + code + " · waiting/retrying"));
            }
            connection.disconnect();
        } catch (Exception e) {
            runOnUiThread(() -> cloudStatus.setText("Cloud relay retrying · " + e.getClass().getSimpleName()));
        }
    }

    private Button actionButton(String label, int fill) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setTextColor(Color.WHITE);
        button.setTextSize(11);
        button.setTypeface(null, 1);
        button.setPadding(5, 10, 5, 10);
        button.setMinHeight(48);
        GradientDrawable shape = new GradientDrawable();
        shape.setColor(fill);
        shape.setCornerRadius(16f);
        shape.setStroke(1, Color.rgb(66, 91, 122));
        button.setBackground(shape);
        button.setElevation(3f);
        return button;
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
        // The foreground bridge service owns the user's requested background lifetime.
        // Do not stop the relay merely because Android destroys the Activity window.
        // Explicit "Stop relay" remains the user's control to stop the service and worker.
        super.onDestroy();
    }

    public static class JsBridge {
        private final Store store; private final MainActivity activity;
        JsBridge(Store s, MainActivity a) { store = s; activity = a; }
        @JavascriptInterface public void onHookInstalled(String origin) { store.hookSupported = true; store.hookInstalled = true; store.addMeta("hook_installed", origin); activity.runOnUiThread(activity::refreshStatus); }
        @JavascriptInterface public void onSocketConnecting(String host) { store.socketConnecting(host); activity.runOnUiThread(activity::refreshStatus); }
        @JavascriptInterface public void onSocketOpen(String host) { store.socketOpen(host); activity.runOnUiThread(activity::refreshStatus); }
        @JavascriptInterface public void onSocketClose(String value) { String[] p = value.split("\\|", 2); if (p.length == 2) store.socketClose(p[0], p[1]); activity.runOnUiThread(activity::refreshStatus); }
        @JavascriptInterface public void onSocketError(String value) { String[] p = value.split("\\|", 2); if (p.length == 2) store.addMeta("socket_error", p[0] + ":" + p[1]); }
        @JavascriptInterface public void onBinaryError(String value) { store.addMeta("binary_error", value); }
        @JavascriptInterface public void onSocketSend(String value) { store.outboundSummary(value); }
        @JavascriptInterface public void onTextFrame(String value) { int at = value.indexOf('|'); if (at > 0) store.acceptText(value.substring(0, at), value.substring(at + 1)); activity.runOnUiThread(activity::refreshStatus); }
        @JavascriptInterface public void onBinaryFrame(String value) { int at = value.indexOf('|'); if (at > 0) store.acceptBinary(value.substring(0, at), value.substring(at + 1)); }
    }

    static class Store {
        private final ArrayDeque<JSONObject> events = new ArrayDeque<>();
        private long id = 1, lastFrameAt;
        private String host = "";
        private boolean websocketSeen, websocketConnected, authenticated, hookSupported, hookInstalled;
        private int streamEventCount, textFrameCount, binaryFrameCount;
        private JSONObject latest;
        private String pendingBinaryEvent = "";
        private String lastParserEvent = "none";
        private String lastParserNamespace = "/";
        private int parsedPriceTickCount, rejectedStreamCount, outboundFrameCount;
        private String lastStreamShape = "none", lastOutboundEvent = "none";
        private String accountMode = "UNKNOWN";
        private int selectedTimeframeSeconds = 0;
        private String latestSymbol = "";

        synchronized void outboundSummary(String value) {
            outboundFrameCount++;
            try {
                JSONObject summary = new JSONObject(value);
                String event = summary.optString("event", "unclassified");
                JSONArray assets = summary.optJSONArray("assets");
                lastOutboundEvent = event + (assets == null ? "" : " " + assets.toString());
                String observedMode = summary.optString("accountMode", "").trim().toUpperCase(java.util.Locale.US);
                if ("DEMO".equals(observedMode) || "LIVE".equals(observedMode)) {
                    if (!accountMode.equals(observedMode)) { latestSymbol = ""; latest = null; }
                    accountMode = observedMode;
                }
                int observedTimeframe = summary.optInt("timeframeSeconds", 0);
                if (observedTimeframe == 60 || observedTimeframe == 300 || observedTimeframe == 900
                        || observedTimeframe == 1800 || observedTimeframe == 3600
                        || observedTimeframe == 14400 || observedTimeframe == 86400) {
                    selectedTimeframeSeconds = observedTimeframe;
                }
                if (outboundFrameCount <= 30) addMeta("outbound_socket_event", lastOutboundEvent);
            } catch (Exception ignored) { lastOutboundEvent = "unclassified"; }
        }
        private String shapeOf(Object node, int depth) {
            if (node == null || depth > 5) return "null";
            if (node instanceof JSONObject) {
                JSONObject o = (JSONObject) node;
                java.util.ArrayList<String> keys = new java.util.ArrayList<>();
                java.util.Iterator<String> it = o.keys();
                while (it.hasNext() && keys.size() < 20) keys.add(it.next());
                java.util.Collections.sort(keys);
                return "object" + keys.toString();
            }
            if (node instanceof JSONArray) {
                JSONArray a = (JSONArray) node;
                StringBuilder b = new StringBuilder("array[").append(a.length()).append("]");
                for (int i=0; i<a.length() && i<5; i++) b.append(i==0?":":",").append(shapeOf(a.opt(i),depth+1));
                return b.toString();
            }
            if (node instanceof String) {
                String value = (String) node;
                if (isSupportedSymbol(value)) return "asset:" + value.toUpperCase(java.util.Locale.US);
                return "string_length:" + value.length();
            }
            if (node instanceof Number) return "number";
            if (node instanceof Boolean) return "boolean";
            return node.getClass().getSimpleName();
        }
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
        private boolean isPocketOptionHost(String value) {
            if (value == null) return false;
            String h = value.toLowerCase(java.util.Locale.US);
            return h.equals("po.market") || h.endsWith(".po.market")
                || h.equals("pocketoption.com") || h.endsWith(".pocketoption.com");
        }
        synchronized void socketConnecting(String value) {
            if (isPocketOptionHost(value)) {
                host = value; websocketSeen = true; websocketConnected = false; authenticated = false;
                accountMode = "UNKNOWN"; latestSymbol = ""; latest = null;
                addMeta("socket_connecting", value);
            } else addMeta("other_socket_host", value);
        }
        synchronized void socketOpen(String value) {
            if (!isPocketOptionHost(value)) { addMeta("rejected_socket_open", value); return; }
            host = value; websocketSeen = true; websocketConnected = true; authenticated = false;
            accountMode = "UNKNOWN"; latestSymbol = ""; latest = null;
            addMeta("socket_open", value);
        }
        synchronized void socketClose(String socketHost, String code) {
            if (isPocketOptionHost(socketHost) && socketHost.equals(host)) {
                websocketConnected = false; authenticated = false;
            }
            addMeta("socket_close", socketHost + ":" + code);
        }

        private boolean isSupportedSymbol(String raw) {
            if (raw == null) return false;
            String symbol = raw.trim().toUpperCase(java.util.Locale.US);
            // Pocket Option forex symbols are six-letter currency pairs, optionally
            // suffixed with _OTC. Accept only a bounded, unambiguous symbol token.
            return symbol.matches("[A-Z]{6}(_OTC)?");
        }

        private JSONObject extractTick(Object node, int depth) {
            if (node == null || depth > 9) return null;
            if (node instanceof JSONArray) {
                JSONArray a = (JSONArray) node;
                if (a.length() >= 3 && a.opt(0) instanceof String) {
                    String symbol = a.optString(0, "");
                    double ts = a.optDouble(1, 0);
                    double price = a.optDouble(2, Double.NaN);
                    if (isSupportedSymbol(symbol) && ts > 0
                            && !Double.isNaN(price) && !Double.isInfinite(price) && price > 0) {
                        JSONObject tick = new JSONObject();
                        try { tick.put("symbol", symbol.trim().toUpperCase(java.util.Locale.US)).put("timestamp", ts).put("price", price); }
                        catch (JSONException ignored) { return null; }
                        return tick;
                    }
                }
                for (int i = 0; i < a.length(); i++) {
                    JSONObject found = extractTick(a.opt(i), depth + 1);
                    if (found != null) return found;
                }
            } else if (node instanceof JSONObject) {
                JSONObject o = (JSONObject) node;
                String symbol = o.optString("symbol", o.optString("asset", ""));
                double ts = o.optDouble("timestamp", o.optDouble("time", o.optDouble("ts", 0)));
                double price = o.optDouble("price", o.optDouble("rate", Double.NaN));
                if (isSupportedSymbol(symbol) && ts > 0
                        && !Double.isNaN(price) && !Double.isInfinite(price) && price > 0) {
                    JSONObject tick = new JSONObject();
                    try { tick.put("symbol", symbol.trim().toUpperCase(java.util.Locale.US)).put("timestamp", ts).put("price", price); }
                    catch (JSONException ignored) { return null; }
                    return tick;
                }
                java.util.Iterator<String> keys = o.keys();
                while (keys.hasNext()) {
                    JSONObject found = extractTick(o.opt(keys.next()), depth + 1);
                    if (found != null) return found;
                }
            }
            return null;
        }

        private void recordTick(JSONObject tick) {
            try {
                double timestamp = tick.optDouble("timestamp", 0);
                double price = tick.optDouble("price", Double.NaN);
                if (timestamp > 1e15) timestamp /= 1000.0;
                if (timestamp > 0 && !Double.isNaN(price) && !Double.isInfinite(price) && price > 0) {
                    latest = new JSONObject();
                    latestSymbol = tick.optString("symbol", "").trim().toUpperCase(java.util.Locale.US);
                    latest.put("symbol", latestSymbol);
                    latest.put("timestamp", timestamp);
                    latest.put("price", price);
                    latest.put("accountMode", accountMode);
                    latest.put("receivedAt", System.currentTimeMillis());
                    latest.put("source", "Pocket Option WebSocket; account mode unverified");
                    parsedPriceTickCount++;
                    add("price_tick", latest);
                }
            } catch (JSONException ignored) {}
        }

        private void addHistory(JSONObject data) {
            if (data == null || !isSupportedSymbol(data.optString("asset", data.optString("symbol", "")))) return;
            int period = data.optInt("period", 0);
            JSONArray raw = data.optJSONArray("candles");
            if (raw == null) raw = data.optJSONArray("history");
            if ((period != 60 && period != 300 && period != 900 && period != 1800
                    && period != 3600 && period != 14400 && period != 86400) || raw == null) return;
            JSONArray candles = new JSONArray();
            for (int i = 0; i < raw.length() && i < 1500; i++) {
                JSONArray row = raw.optJSONArray(i);
                if (row == null || row.length() < 5) continue;
                double ts = row.optDouble(0, 0);
                double open = row.optDouble(1, Double.NaN);
                double close = row.optDouble(2, Double.NaN);
                double high = row.optDouble(3, Double.NaN);
                double low = row.optDouble(4, Double.NaN);
                if (ts <= 0 || Double.isNaN(open) || Double.isNaN(close)
                        || Double.isNaN(high) || Double.isNaN(low)) continue;
                if (ts > 1e12) ts = ts / 1000.0;
                if (open <= 0 || close <= 0 || high < Math.max(open, close)
                        || low > Math.min(open, close) || low <= 0) continue;
                JSONObject candle = new JSONObject();
                try {
                    candle.put("timestamp", ts).put("open", open).put("high", high)
                          .put("low", low).put("close", close);
                    candles.put(candle);
                } catch (JSONException ignored) {}
            }
            if (candles.length() > 0) {
                JSONObject history = new JSONObject();
                try {
                    history.put("symbol", data.optString("asset", data.optString("symbol", "")).trim().toUpperCase(java.util.Locale.US))
                           .put("accountMode", accountMode).put("period", period).put("candles", candles);
                    add("history_candles", history);
                } catch (JSONException ignored) {}
            }
        }

        synchronized void acceptText(String socketHost, String frame) {
            if (!isPocketOptionHost(socketHost) || !socketHost.equalsIgnoreCase(host) || !websocketConnected) return;
            lastFrameAt = System.currentTimeMillis(); textFrameCount++;
            if (frame == null || frame.length() > 250000) return;
            try {
                SocketIoEventParser.Packet packet = SocketIoEventParser.parse(frame);
                if (packet == null) return;
                lastParserEvent = packet.event.isEmpty() ? "unnamed" : packet.event;
                lastParserNamespace = packet.namespace;
                if (packet.type == 5) {
                    if (packet.attachments != 1) {
                        pendingBinaryEvent = "";
                        addMeta("binary_attachment_count_unsupported", String.valueOf(packet.attachments));
                        return;
                    }
                    pendingBinaryEvent = packet.event;
                    addMeta("binary_header_seen", packet.event);
                    return;
                }
                if ("successauth".equals(packet.event)) {
                    authenticated = true;
                    add("auth_confirmed", new JSONObject());
                } else if ("updateStream".equals(packet.event)) {
                    streamEventCount++;
                    lastStreamShape = shapeOf(packet.data, 0);
                    add("updateStream", one("event", packet.event));
                    JSONObject tick = extractTick(packet.data, 0);
                    if (tick != null) recordTick(tick);
                    else rejectedStreamCount++;
                } else if ("updateHistoryNewFast".equals(packet.event)) {
                    addHistory(packet.data.optJSONObject(1));
                } else if ("updateAssets".equals(packet.event)) {
                    add("asset_catalogue_seen", new JSONObject());
                } else if (!packet.event.isEmpty()) {
                    addMeta("socket_event_seen", packet.event);
                }
            } catch (Exception parseError) {
                lastParserEvent = "malformed_socketio_packet";
                addMeta("socket_parse_error", parseError.getClass().getSimpleName());
            }
        }

        synchronized void acceptBinary(String socketHost, String base64) {
            if (!isPocketOptionHost(socketHost) || !socketHost.equalsIgnoreCase(host) || !websocketConnected) return;
            lastFrameAt = System.currentTimeMillis(); binaryFrameCount++;
            if (base64 == null || base64.isEmpty()) return;
            String eventName = pendingBinaryEvent;
            pendingBinaryEvent = "";
            if (eventName.isEmpty()) {
                addMeta("orphan_binary_frame", "no_pending_event_header");
                return;
            }
            try {
                byte[] decoded = Base64.decode(base64, Base64.DEFAULT);
                String json = new String(decoded, StandardCharsets.UTF_8);
                String trimmed = json.trim();
                if ("updateHistoryNewFast".equals(eventName) && trimmed.startsWith("{")) {
                    addHistory(new JSONObject(trimmed));
                } else {
                    if ("updateStream".equals(eventName) && trimmed.startsWith("{")) {
                        JSONObject tick = extractTick(new JSONObject(trimmed), 0);
                        if (tick != null) recordTick(tick);
                    } else {
                        JSONArray payload = new JSONArray(json);
                        if ("updateStream".equals(eventName) && payload.length() > 0) {
                            JSONObject tick = extractTick(payload, 0);
                            if (tick != null) recordTick(tick);
                        } else if ("updateHistoryNewFast".equals(eventName) && payload.length() > 0) {
                            addHistory(payload.optJSONObject(0));
                        } else {
                            addMeta("binary_event_ignored", eventName);
                        }
                    }
                }
            } catch (Exception parseError) {
                addMeta("binary_decode_error", parseError.getClass().getSimpleName());
            }
        }
        synchronized JSONObject health() {
            JSONObject j = new JSONObject();
            try {
                j.put("ok", true).put("app", "PHOENIX 3.0 PRO • POCKET BRIDGE")
                 .put("hookSupported", hookSupported).put("hookInstalled", hookInstalled)
                 .put("websocketSeen", websocketSeen).put("websocketConnected", websocketConnected)
                 .put("websocketHost", host).put("authenticated", authenticated)
                 .put("accountMode", accountMode).put("selectedTimeframeSeconds", selectedTimeframeSeconds)
                 .put("latestSymbol", latestSymbol)
                 .put("streamEventCount", streamEventCount).put("textFrameCount", textFrameCount)
                 .put("binaryFrameCount", binaryFrameCount).put("lastFrameAt", lastFrameAt)
                 .put("lastParserEvent", lastParserEvent).put("lastParserNamespace", lastParserNamespace)
                 .put("parsedPriceTickCount", parsedPriceTickCount).put("rejectedStreamCount", rejectedStreamCount)
                 .put("outboundFrameCount", outboundFrameCount).put("lastOutboundEvent", lastOutboundEvent)
                 .put("lastStreamShape", lastStreamShape);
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
                } else body = new JSONObject().put("name", "PHOENIX 3.0 PRO • POCKET BRIDGE")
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
