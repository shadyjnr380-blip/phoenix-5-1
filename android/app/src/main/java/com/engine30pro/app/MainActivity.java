package com.engine30pro.app;

import android.app.Activity;
import android.os.Bundle;
import android.view.View;
import android.webkit.WebChromeClient;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.graphics.Color;
import android.content.SharedPreferences;
import android.view.Gravity;
import android.view.inputmethod.InputMethodManager;
import android.content.Context;

public class MainActivity extends Activity {
    private static final String PREFS = "engine30pro";
    private static final String DEFAULT_DASHBOARD_URL = "https://engine30pro-secure-gateway-development.up.railway.app/";
    private WebView web;
    private LinearLayout setup;
    private EditText address;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        String saved = getSharedPreferences(PREFS, MODE_PRIVATE).getString("dashboard_url", "");
        if (saved.isEmpty()) {
            saved = DEFAULT_DASHBOARD_URL;
            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString("dashboard_url", saved).apply();
        }
        showDashboard(saved);
    }

    private void showSetup() {
        setup = new LinearLayout(this);
        setup.setOrientation(LinearLayout.VERTICAL);
        setup.setGravity(Gravity.CENTER);
        setup.setPadding(28, 32, 28, 32);
        setup.setBackgroundColor(Color.rgb(248, 250, 249));
        TextView title = new TextView(this);
        title.setText("ENGINE 3.0 PRO");
        title.setTextColor(Color.rgb(12, 48, 37));
        title.setTextSize(25);
        title.setGravity(Gravity.CENTER);
        title.setPadding(0, 0, 0, 14);
        setup.addView(title);
        TextView note = new TextView(this);
        note.setText("Connect to your secure ENGINE 3.0 PRO dashboard.");
        note.setTextColor(Color.DKGRAY);
        note.setGravity(Gravity.CENTER);
        note.setPadding(0, 0, 0, 18);
        setup.addView(note);
        address = new EditText(this);
        address.setSingleLine(true);
        address.setHint("https://your-dashboard.example");
        address.setTextColor(Color.BLACK);
        address.setInputType( android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        setup.addView(address, new LinearLayout.LayoutParams(-1, -2));
        Button connect = new Button(this);
        connect.setText("Connect");
        setup.addView(connect);
        connect.setOnClickListener(v -> {
            String url = address.getText().toString().trim();
            if (!url.startsWith("https://") || url.length() < 13) {
                address.setError("Enter a valid HTTPS dashboard address");
                return;
            }
            getSharedPreferences(PREFS, MODE_PRIVATE).edit().putString("dashboard_url", url).apply();
            ((InputMethodManager)getSystemService(Context.INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(address.getWindowToken(), 0);
            showDashboard(url);
        });
        setContentView(setup);
    }

    private void showDashboard(String url) {
        web = new WebView(this);
        web.setBackgroundColor(Color.rgb(5, 18, 14));
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, String target) {
                return !target.startsWith("https://");
            }
        });
        web.setWebChromeClient(new WebChromeClient());
        setContentView(web);
        web.loadUrl(url);
    }

    @Override public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
}
