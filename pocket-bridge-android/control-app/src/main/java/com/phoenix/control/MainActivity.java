package com.phoenix.control;

import android.app.Activity;
import android.app.AlertDialog;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.view.Gravity;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MainActivity extends Activity {
    private static final String API = "https://phoenix-3-0-pro-development.up.railway.app";
    private static final String PREFS = "phoenix_control";
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private TextView status, toggle, history;
    private Button alerts;
    private boolean updating = false;
    private boolean enabled = false;
    private String token = "";

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        token = getSharedPreferences(PREFS, MODE_PRIVATE).getString("control_token", "");
        getWindow().setStatusBarColor(Color.rgb(10, 18, 34));
        getWindow().setNavigationBarColor(Color.rgb(7, 13, 25));
        if (android.os.Build.VERSION.SDK_INT >= 23) getWindow().getDecorView().setSystemUiVisibility(0);
        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setFitsSystemWindows(true);
        root.setPadding(18, 8, 18, 16);
        root.setBackgroundColor(Color.rgb(10, 18, 34));
        TextView title = new TextView(this);
        title.setText("PHOENIX 3.0 PRO\nCONTROL CENTRE");
        title.setTextColor(Color.WHITE); title.setTextSize(22); title.setTypeface(null, 1);
        title.setGravity(Gravity.CENTER); title.setPadding(0, 10, 0, 12);
        root.addView(title);
        status = text("Connecting to the central brain…", 14);
        root.addView(status);
        toggle = text("BRAIN + TELEGRAM: CHECKING…", 18);
        toggle.setGravity(Gravity.CENTER);
        toggle.setPadding(12, 18, 12, 18);
        toggle.setBackground(toggleBackground(Color.rgb(20, 34, 56)));
        root.addView(toggle);
        alerts = button("ACTIVATE BRAIN + TELEGRAM");
        alerts.setOnClickListener(v -> setNotifications(!enabled));
        root.addView(alerts);
        Button refresh = button("REFRESH BRAIN STATUS");
        refresh.setOnClickListener(v -> refreshAll()); root.addView(refresh);
        Button journal = button("PREDICTION HISTORY & RESULTS");
        journal.setOnClickListener(v -> loadHistory()); root.addView(journal);
        Button access = button("SECURITY  ·  CHANGE ACCESS KEY");
        access.setOnClickListener(v -> promptToken()); root.addView(access);
        history = text("Prediction history will appear here.", 13);
        ScrollView scroll = new ScrollView(this); scroll.addView(history);
        root.addView(scroll, new LinearLayout.LayoutParams(-1, 0, 1));
        setContentView(root);
        if (token.isEmpty()) promptToken(); else refreshAll();
    }

    private TextView text(String value, int size) {
        TextView t = new TextView(this); t.setText(value); t.setTextColor(Color.rgb(205,218,238));
        t.setTextSize(size); t.setPadding(0, 10, 0, 10); return t;
    }
    private GradientDrawable toggleBackground(int color) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(24f);
        d.setStroke(1, Color.rgb(48, 78, 112));
        return d;
    }

    private Button button(String value) {
        Button b = new Button(this);
        b.setText(value);
        b.setAllCaps(false);
        b.setTextColor(Color.WHITE);
        b.setTextSize(14);
        b.setTypeface(null, 1);
        b.setPadding(18, 14, 18, 14);
        b.setMinHeight(54);
        b.setBackground(toggleBackground(Color.rgb(27, 63, 105)));
        b.setElevation(5f);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(-1, -2);
        lp.setMargins(0, 7, 0, 7);
        b.setLayoutParams(lp);
        return b;
    }
    private void promptToken() {
        EditText input = new EditText(this); input.setSingleLine(true);
        input.setHint("Existing PHOENIX private control key");
        input.setInputType(129);
        if (!token.isEmpty()) input.setText(token);
        new AlertDialog.Builder(this).setTitle("Secure backend access")
            .setMessage("Enter your existing PHOENIX dashboard access key. It is stored privately on this phone and sent only over HTTPS.")
            .setView(input).setPositiveButton("Save", (d,w) -> {
                String value = input.getText().toString().trim();
                if (value.length() < 24) { status.setText("Access key is too short."); return; }
                token = value;
                getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString("control_token", token).apply();
                refreshAll();
            }).setNegativeButton("Cancel", null).show();
    }

    private JSONObject request(String path, String method, JSONObject body) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(API + path).openConnection();
        c.setRequestMethod(method); c.setConnectTimeout(9000); c.setReadTimeout(12000);
        c.setRequestProperty("Authorization", "Bearer " + token);
        c.setRequestProperty("Accept", "application/json");
        if (body != null) {
            c.setDoOutput(true); c.setRequestProperty("Content-Type", "application/json");
            byte[] bytes = body.toString().getBytes(StandardCharsets.UTF_8);
            try (OutputStream out = c.getOutputStream()) { out.write(bytes); }
        }
        int code = c.getResponseCode();
        BufferedReader reader = new BufferedReader(new InputStreamReader(
            code >= 200 && code < 300 ? c.getInputStream() : c.getErrorStream(), StandardCharsets.UTF_8));
        StringBuilder out = new StringBuilder(); String line;
        while ((line = reader.readLine()) != null) out.append(line);
        reader.close(); c.disconnect();
        JSONObject result = new JSONObject(out.toString());
        if (code < 200 || code >= 300) throw new Exception(result.optString("detail", "HTTP " + code));
        return result;
    }

    private void refreshAll() {
        if (token.isEmpty()) { status.setText("Access key required."); return; }
        status.setText("Checking the central brain…");
        io.execute(() -> {
            try {
                JSONObject s = request("/api/status", "GET", null);
                JSONObject n = request("/api/telegram/notifications", "GET", null);
                boolean on = n.optBoolean("predictions_enabled", false);
                runOnUiThread(() -> {
                    enabled = on;
                    JSONObject feed = s.optJSONObject("feed");
                    JSONObject signals = s.optJSONObject("signals");
                    JSONObject training = s.optJSONObject("training");
                    JSONObject tg = s.optJSONObject("telegram");
                    status.setText("BRAIN / BACKEND\nFeed: " + (feed == null ? "UNKNOWN" : feed.optString("status")) +
                        "\nSignal worker: " + (signals == null ? "UNKNOWN" : signals.optString("status")) +
                        "\nLearning: " + (training == null ? "UNKNOWN" : training.optString("status")) +
                        "\nTelegram connection: " + (tg == null ? "UNKNOWN" : tg.optString("status")));
                    updateToggle();
                });
            } catch (Exception e) { runOnUiThread(() -> status.setText("Backend unavailable: " + e.getMessage())); }
        });
    }

    private void updateToggle() {
        toggle.setText("BRAIN + TELEGRAM: " + (enabled ? "ACTIVE" : "OFF") +
            "\n" + (enabled
                ? "The brain is searching for eligible predictions. Telegram delivers a message when one is recorded."
                : "Prediction generation and Telegram prediction alerts are switched off."));
        toggle.setBackground(toggleBackground(enabled
            ? Color.rgb(13, 77, 66) : Color.rgb(35, 43, 59)));
        if (alerts != null) alerts.setText(enabled
            ? "TURN BRAIN + TELEGRAM OFF" : "ACTIVATE BRAIN + TELEGRAM");
    }

    private void setNotifications(boolean value) {
        if (token.isEmpty()) { promptToken(); return; }
        if (updating) return;
        updating = true;
        if (alerts != null) alerts.setEnabled(false);
        toggle.setText(value ? "ACTIVATING THE BRAIN…" : "STOPPING THE BRAIN…");
        io.execute(() -> {
            try {
                JSONObject body = new JSONObject().put("enabled", value);
                JSONObject saved = request("/api/telegram/notifications", "POST", body);
                boolean requested = saved.optBoolean("predictions_enabled", false);
                JSONObject verified = request("/api/telegram/notifications", "GET", null);
                boolean confirmed = verified.optBoolean("predictions_enabled", false);
                if (requested != value || confirmed != value) {
                    throw new Exception("Server did not confirm the requested setting.");
                }
                runOnUiThread(() -> {
                    enabled = confirmed;
                    updating = false;
                    if (alerts != null) alerts.setEnabled(true);
                    updateToggle();
                    status.setText(value ? "Master switch verified: brain is active and waiting for eligible data/predictions." : "Master switch verified: brain stopped and Telegram alerts disabled.");
                });
            } catch (Exception e) {
                runOnUiThread(() -> {
                    updating = false;
                    if (alerts != null) alerts.setEnabled(true);
                    toggle.setText("SETTING NOT CONFIRMED\n" + e.getMessage());
                    refreshAll();
                });
            }
        });
    }

    private void loadHistory() {
        if (token.isEmpty()) { promptToken(); return; }
        history.setText("Loading canonical prediction journal…");
        io.execute(() -> {
            try {
                JSONArray rows = request("/api/predictions", "GET", null).optJSONArray("items");
                StringBuilder out = new StringBuilder("CANONICAL PREDICTION HISTORY\n\n");
                if (rows == null || rows.length() == 0) out.append("No predictions recorded yet.");
                else for (int i=0; i<rows.length(); i++) {
                    JSONObject r = rows.getJSONObject(i);
                    out.append("#").append(r.optInt("id")).append("  ")
                       .append(r.optString("direction")).append("\n")
                       .append(r.optString("symbol")).append(" · ")
                       .append(r.optString("outcome", "PENDING")).append("\n")
                       .append("Created: ").append(r.optString("created_at")).append("\n")
                       .append("Expiry: ").append(r.optString("expiry_at")).append("\n")
                       .append("Entry: ").append(r.isNull("entry_price") ? "pending" : r.opt("entry_price")).append("\n")
                       .append("Exit: ").append(r.isNull("exit_price") ? "pending" : r.opt("exit_price")).append("\n")
                       .append(r.optString("result_detail", "")).append("\n\n");
                }
                String value = out.toString();
                runOnUiThread(() -> history.setText(value));
            } catch (Exception e) { runOnUiThread(() -> history.setText("History unavailable: " + e.getMessage())); }
        });
    }

    @Override protected void onDestroy() {
        io.shutdownNow();
        super.onDestroy();
    }
}
