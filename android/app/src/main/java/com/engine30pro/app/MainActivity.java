package com.engine30pro.app;

import android.app.Activity;
import android.os.Bundle;
import android.webkit.WebChromeClient;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.graphics.Color;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;

public class MainActivity extends Activity {
    private static final String APP_ORIGIN = "https://appassets.androidplatform.net";
    private WebView web;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        showBundledDashboard();
    }

    private void showBundledDashboard() {
        web = new WebView(this);
        web.setBackgroundColor(Color.rgb(5, 18, 14));
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, String target) {
                return !target.startsWith(APP_ORIGIN + "/");
            }
        });
        web.setWebChromeClient(new WebChromeClient());
        setContentView(web);
        try (InputStream input = getAssets().open("index.html");
             ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int count;
            while ((count = input.read(buffer)) != -1) output.write(buffer, 0, count);
            String html = output.toString(StandardCharsets.UTF_8.name());
            web.loadDataWithBaseURL(APP_ORIGIN + "/assets/", html, "text/html", "UTF-8", null);
        } catch (Exception error) {
            android.widget.TextView fallback = new android.widget.TextView(this);
            fallback.setText("ENGINE 3.0 PRO\nThe bundled dashboard could not be loaded. Please reinstall the latest app.");
            fallback.setTextColor(Color.WHITE);
            fallback.setBackgroundColor(Color.rgb(5, 18, 14));
            fallback.setGravity(android.view.Gravity.CENTER);
            setContentView(fallback);
        }
    }

    @Override public void onBackPressed() {
        if (web != null && web.canGoBack()) web.goBack();
        else super.onBackPressed();
    }
}
