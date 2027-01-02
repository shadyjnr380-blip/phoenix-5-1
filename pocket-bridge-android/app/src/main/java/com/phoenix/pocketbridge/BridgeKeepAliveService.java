package com.phoenix.pocketbridge;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Context;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

public final class BridgeKeepAliveService extends Service {
    private static final String CHANNEL = "phoenix_market_bridge";
    private static final int NOTIFICATION_ID = 3010;
    private PowerManager.WakeLock wakeLock;
    private ScheduledExecutorService relayExecutor;

    @Override public void onCreate() {
        super.onCreate();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel channel = new NotificationChannel(
                CHANNEL, "PHOENIX market feed relay", NotificationManager.IMPORTANCE_LOW);
            channel.setDescription("Keeps the user-requested read-only Pocket Option DEMO/LIVE relay active.");
            NotificationManager manager = getSystemService(NotificationManager.class);
            if (manager != null) manager.createNotificationChannel(channel);
        }
        PowerManager manager = (PowerManager) getSystemService(Context.POWER_SERVICE);
        if (manager != null) {
            wakeLock = manager.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Phoenix30Pro:MarketBridge");
            wakeLock.setReferenceCounted(false);
            wakeLock.acquire();
        }
        Notification notification = new Notification.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("PHOENIX INTELLIGENCE • Market bridge active")
            .setContentText("Read-only Pocket Option market relay is running.")
            .setCategory(Notification.CATEGORY_SERVICE)
            .setOngoing(true)
            .build();
        startForeground(NOTIFICATION_ID, notification);
    }

    @Override public int onStartCommand(android.content.Intent intent, int flags, int startId) {
        if (relayExecutor == null || relayExecutor.isShutdown()) {
            relayExecutor = Executors.newSingleThreadScheduledExecutor(r -> {
                Thread thread = new Thread(r, "phoenix-market-feed-relay");
                thread.setDaemon(false);
                return thread;
            });
            relayExecutor.scheduleWithFixedDelay(
                () -> MainActivity.relayBatchFromService(getApplicationContext()), 0, 2, TimeUnit.SECONDS);
        }
        return START_STICKY;
    }

    @Override public IBinder onBind(android.content.Intent intent) { return null; }

    @Override public void onDestroy() {
        if (relayExecutor != null) { relayExecutor.shutdownNow(); relayExecutor = null; }
        if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
        super.onDestroy();
    }
}