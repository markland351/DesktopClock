package com.nomos.desktopclock;

import android.Manifest;
import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.Settings;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.widget.Toast;

/** 应用主界面：全屏显示表盘，长按弹出菜单；开启“悬浮窗置顶”后转入系统悬浮窗。 */
public class MainActivity extends Activity implements ClockMenu.Host {
    private static final int REQ_OVERLAY = 101;
    private static final int REQ_NOTIF = 102;

    private ClockView clockView;
    private ClockConfig config;
    private ChimePlayer chimePlayer;
    private HourlyChime hourlyChime;
    private boolean pendingOverlayStart = false;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        config = new ClockConfig(this);
        chimePlayer = new ChimePlayer(this);
        hourlyChime = new HourlyChime(config, chimePlayer);

        clockView = new ClockView(this);
        clockView.setOpacity(config.getAlpha());
        clockView.setOnFrameListener(hourlyChime::onFrame);
        clockView.setOnLongClickListener(v -> {
            ClockMenu.show(this);
            return true;
        });
        setContentView(clockView);

        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        goFullscreen();

        if (!config.isHintShown()) {
            config.setHintShown();
            Toast.makeText(this, "长按表盘打开菜单", Toast.LENGTH_LONG).show();
        }

        // 进程被杀 / 重启后恢复悬浮窗（对应桌面版重启后仍置顶）
        if (config.isOverlayEnabled() && Settings.canDrawOverlays(this)) {
            clockView.post(() -> {
                Intent intent = new Intent(this, OverlayService.class);
                startForegroundService(intent);
            });
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        // 从桌面图标或通知回到应用时，把时钟从悬浮窗收回应用内
        if (OverlayService.isRunning()) {
            OverlayService.stop(this);
            config.setOverlayEnabled(false);
        }
        if (clockView != null) {
            clockView.setOpacity(config.getAlpha());
            clockView.invalidate();
        }
        goFullscreen();
    }

    private void goFullscreen() {
        Window w = getWindow();
        if (Build.VERSION.SDK_INT >= 30) {
            w.setDecorFitsSystemWindows(false);
            WindowInsetsController controller = w.getInsetsController();
            if (controller != null) {
                controller.hide(WindowInsets.Type.statusBars() | WindowInsets.Type.navigationBars());
                controller.setSystemBarsBehavior(
                        WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            }
        } else {
            w.getDecorView().setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_LAYOUT_STABLE);
        }
        if (Build.VERSION.SDK_INT >= 28) {
            WindowManager.LayoutParams lp = w.getAttributes();
            lp.layoutInDisplayCutoutMode =
                    WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES;
            w.setAttributes(lp);
        }
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            goFullscreen();
        }
    }

    // ------------------------------------------------------------ 悬浮窗权限流程
    @Override
    public void requestOverlay(boolean enable) {
        if (!enable) {
            OverlayService.stop(this);
            config.setOverlayEnabled(false);
            return;
        }
        if (!Settings.canDrawOverlays(this)) {
            pendingOverlayStart = true;
            try {
                Intent intent = new Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                        Uri.parse("package:" + getPackageName()));
                startActivityForResult(intent, REQ_OVERLAY);
            } catch (Exception e) {
                pendingOverlayStart = false;
                Toast.makeText(this, "无法打开悬浮窗权限设置", Toast.LENGTH_SHORT).show();
            }
            return;
        }
        continueStartOverlay();
    }

    private void continueStartOverlay() {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            pendingOverlayStart = true;
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIF);
            return;
        }
        startOverlayNow();
    }

    private void startOverlayNow() {
        config.setOverlayEnabled(true);
        Intent intent = new Intent(this, OverlayService.class);
        startForegroundService(intent);
        moveTaskToBack(true);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_OVERLAY) {
            boolean pending = pendingOverlayStart;
            pendingOverlayStart = false;
            if (pending) {
                if (Settings.canDrawOverlays(this)) {
                    continueStartOverlay();
                } else {
                    Toast.makeText(this, "未授予悬浮窗权限", Toast.LENGTH_SHORT).show();
                }
            }
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions,
                                           int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_NOTIF) {
            boolean pending = pendingOverlayStart;
            pendingOverlayStart = false;
            if (pending) {
                // 即使未授予通知权限，前台服务仍可运行
                startOverlayNow();
            }
        }
    }

    // ------------------------------------------------------------ ClockMenu.Host
    @Override
    public Context getContext() {
        return this;
    }

    @Override
    public boolean isOverlayMode() {
        return false;
    }

    @Override
    public boolean isOverlayActive() {
        return OverlayService.isRunning();
    }

    @Override
    public HourlyChime getHourlyChime() {
        return hourlyChime;
    }

    @Override
    public void applyOpacity(float alpha) {
        if (clockView != null) {
            clockView.setOpacity(alpha);
        }
    }

    @Override
    public void exitApp() {
        OverlayService.stop(this);
        config.setOverlayEnabled(false);
        finishAffinity();
    }

    @Override
    protected void onDestroy() {
        if (chimePlayer != null) {
            chimePlayer.release();
        }
        super.onDestroy();
    }
}
