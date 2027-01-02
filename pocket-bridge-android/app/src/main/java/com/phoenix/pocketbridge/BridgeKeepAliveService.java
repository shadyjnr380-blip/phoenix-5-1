package com.phoenix.pocketbridge;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.Context;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;

public final class BridgeKeepAliveService extends Service {
    private static final String CHANNEL = "phoenix_otc_bridge";
    private static final int NOTIFICATION_ID = 3010;
    private PowerManager.WakeLock wakeLock;

    @Override public void onCreate() {
        super.onCreate();
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel channel = new NotificationChannel(
                CHANNEL, "PHOENIX OTC feed relay", NotificationManager.IMPORTANCE_LOW);
            channel.setDescription("Keeps the user-requested read-only Pocket Option market relay active.");
            NotificationManager manager = getSystemService(NotificationManager.class);
            if (manager != null) manager.createNotificationChannel(channel);
        }
        PowerManager manager = (PowerManager) getSystemService(Context.POWER_SERVICE);
        if (manager != null) {
            wakeLock = manager.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "Phoenix30Pro:OTCBridge");
            wakeLock.setReferenceCounted(false);
            wakeLock.acquire();
        }
        Notification notification = new Notification.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("PHOENIX 3.0 PRO • Pocket Bridge active")
            .setContentText("Read-only Pocket Option market relay is running.")
            .setCategory(Notification.CATEGORY_SERVICE)
            .setOngoing(true)
            .build();
        startForeground(NOTIFICATION_ID, notification);
    }

    @Override public int onStartCommand(android.content.Intent intent, int flags, int startId) {
        return START_STICKY;
    }

    @Override public IBinder onBind(android.content.Intent intent) { return null; }

    @Override public void onDestroy() {
        if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
        super.onDestroy();
    }
}