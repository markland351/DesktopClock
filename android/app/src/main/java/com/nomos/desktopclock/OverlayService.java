package com.nomos.desktopclock;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.PixelFormat;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.util.DisplayMetrics;
import android.view.Gravity;
import android.view.MotionEvent;
import android.view.View;
import android.view.ViewConfiguration;
import android.view.WindowManager;

import java.time.LocalDateTime;

/**
 * 悬浮窗前台服务：在桌面（其他应用）之上显示可拖动、可长按菜单的时钟，
 * 对应桌面版的“窗口置顶”功能。
 */
public class OverlayService extends Service implements ClockMenu.Host, ClockView.OnFrameListener {
    private static final String CHANNEL_ID = "desktop_clock";
    private static final int NOTIF_ID = 1;
    private static final String ACTION_STOP = "com.nomos.desktopclock.action.STOP_OVERLAY";
    private static final float OVERLAY_WIDTH_DP = 260f;

    private static volatile boolean running = false;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private ClockConfig config;
    private ChimePlayer chimePlayer;
    private HourlyChime hourlyChime;
    private Runnable chimeTick;
    private WindowManager wm;
    private ClockView clockView;
    private WindowManager.LayoutParams lp;
    private int touchSlop;
    private float downRawX;
    private float downRawY;
    private int downX;
    private int downY;
    private boolean dragging = false;
    private Runnable longPressRunnable;

    public static boolean isRunning() {
        return running;
    }

    public static void stop(Context context) {
        context.getApplicationContext().stopService(new Intent(context, OverlayService.class));
    }

    @Override
    public void onCreate() {
        super.onCreate();
        running = true;
        config = new ClockConfig(this);
        chimePlayer = new ChimePlayer(this);
        hourlyChime = new HourlyChime(config, chimePlayer);
        touchSlop = ViewConfiguration.get(this).getScaledTouchSlop();
        createNotificationChannel();
        // 息屏兜底：悬浮窗不保持屏幕常亮，屏幕关闭时没有帧回调，
        // 整点报时会因错过 0-2 分钟窗口而漏报；用 30s 定时器独立驱动
        chimeTick = new Runnable() {
            @Override
            public void run() {
                if (hourlyChime != null) {
                    hourlyChime.onTick(LocalDateTime.now());
                }
                handler.postDelayed(this, 30_000L);
            }
        };
        handler.postDelayed(chimeTick, 30_000L);
    }

    private void createNotificationChannel() {
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        if (nm == null) {
            return;
        }
        NotificationChannel channel = new NotificationChannel(
                CHANNEL_ID, "桌面时钟", NotificationManager.IMPORTANCE_LOW);
        channel.setDescription("悬浮窗时钟运行状态");
        nm.createNotificationChannel(channel);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            config.setOverlayEnabled(false);
            stopSelf();
            return START_NOT_STICKY;
        }
        startForegroundCompat();
        showOverlay();
        return START_STICKY;
    }

    private void startForegroundCompat() {
        Intent open = new Intent(this, MainActivity.class);
        open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent contentPi = PendingIntent.getActivity(this, 0, open,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Intent stop = new Intent(this, OverlayService.class).setAction(ACTION_STOP);
        PendingIntent stopPi = PendingIntent.getService(this, 1, stop,
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        Notification.Builder builder = new Notification.Builder(this, CHANNEL_ID)
                .setSmallIcon(R.drawable.ic_stat_clock)
                .setContentTitle("桌面时钟")
                .setContentText("悬浮窗显示中，点按返回应用")
                .setContentIntent(contentPi)
                .setOngoing(true)
                .addAction(0, "关闭悬浮窗", stopPi)
                .setCategory(Notification.CATEGORY_SERVICE);
        Notification notification = builder.build();
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTIF_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        } else {
            startForeground(NOTIF_ID, notification);
        }
    }

    private void showOverlay() {
        if (clockView != null) {
            return;
        }
        wm = (WindowManager) getSystemService(WINDOW_SERVICE);
        if (wm == null) {
            stopSelf();
            return;
        }
        DisplayMetrics dm = getResources().getDisplayMetrics();
        int wPx = Math.round(OVERLAY_WIDTH_DP * dm.density);
        int hPx = Math.round(wPx * (float) ClockRenderer.H / ClockRenderer.W);

        clockView = new ClockView(this);
        clockView.setOpacity(config.getAlpha());
        clockView.setOnFrameListener(this);

        lp = new WindowManager.LayoutParams(
                wPx, hPx,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
                        | WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT);
        lp.gravity = Gravity.TOP | Gravity.START;

        int x = config.getOverlayX();
        int y = config.getOverlayY();
        if (x == Integer.MIN_VALUE || y == Integer.MIN_VALUE) {
            x = dm.widthPixels - wPx - Math.round(16 * dm.density);
            y = Math.round(48 * dm.density);
        }
        x = Math.max(0, Math.min(Math.max(0, dm.widthPixels - wPx), x));
        y = Math.max(0, Math.min(Math.max(0, dm.heightPixels - hPx), y));
        lp.x = x;
        lp.y = y;

        clockView.setOnTouchListener((v, ev) -> {
            switch (ev.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    dragging = false;
                    downRawX = ev.getRawX();
                    downRawY = ev.getRawY();
                    downX = lp.x;
                    downY = lp.y;
                    cancelLongPress();
                    longPressRunnable = () -> ClockMenu.show(OverlayService.this);
                    handler.postDelayed(longPressRunnable, 450);
                    return true;
                case MotionEvent.ACTION_MOVE: {
                    float dx = ev.getRawX() - downRawX;
                    float dy = ev.getRawY() - downRawY;
                    if (!dragging && Math.hypot(dx, dy) > touchSlop) {
                        dragging = true;
                        cancelLongPress();
                    }
                    if (dragging) {
                        lp.x = downX + Math.round(dx);
                        lp.y = downY + Math.round(dy);
                        wm.updateViewLayout(clockView, lp);
                    }
                    return true;
                }
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    cancelLongPress();
                    if (dragging) {
                        dragging = false;
                        config.setOverlayPos(lp.x, lp.y);
                    }
                    return true;
                default:
                    return true;
            }
        });

        try {
            wm.addView(clockView, lp);
        } catch (Exception e) {
            clockView = null;
            stopSelf();
        }
    }

    private void cancelLongPress() {
        if (longPressRunnable != null) {
            handler.removeCallbacks(longPressRunnable);
            longPressRunnable = null;
        }
    }

    @Override
    public void onFrame(LocalDateTime now) {
        hourlyChime.onFrame(now);
    }

    // ------------------------------------------------------------ ClockMenu.Host
    @Override
    public Context getContext() {
        return this;
    }

    @Override
    public boolean isOverlayMode() {
        return true;
    }

    @Override
    public boolean isOverlayActive() {
        return true;
    }

    @Override
    public HourlyChime getHourlyChime() {
        return hourlyChime;
    }

    @Override
    public void requestOverlay(boolean enable) {
        if (!enable) {
            config.setOverlayEnabled(false);
            stopSelf();
        }
    }

    @Override
    public void applyOpacity(float alpha) {
        if (clockView != null) {
            clockView.setOpacity(alpha);
        }
    }

    @Override
    public void exitApp() {
        config.setOverlayEnabled(false);
        stopForeground(STOP_FOREGROUND_REMOVE);
        stopSelf();
        // 与桌面版“退出时钟”一致：连应用任务一起退出
        Intent main = new Intent(this, MainActivity.class);
        main.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        startActivity(main);
        android.os.Process.killProcess(android.os.Process.myPid());
    }

    @Override
    public void onDestroy() {
        running = false;
        cancelLongPress();
        if (chimeTick != null) {
            handler.removeCallbacks(chimeTick);
            chimeTick = null;
        }
        handler.removeCallbacksAndMessages(null);
        if (clockView != null && wm != null) {
            try {
                wm.removeView(clockView);
            } catch (Exception ignored) {
            }
        }
        clockView = null;
        if (chimePlayer != null) {
            chimePlayer.release();
        }
        config.setOverlayEnabled(false);
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
