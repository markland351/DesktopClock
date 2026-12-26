package com.nomos.desktopclock;

import android.app.AlertDialog;
import android.content.Context;
import android.graphics.Typeface;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.TextView;

/** 长按表盘弹出的菜单，与桌面版右键菜单功能一一对应。 */
final class ClockMenu {
    interface Host {
        Context getContext();

        boolean isOverlayMode();

        boolean isOverlayActive();

        HourlyChime getHourlyChime();

        void requestOverlay(boolean enable);

        void applyOpacity(float alpha);

        void exitApp();
    }

    private static final float[] ALPHA_VALUES = {1.0f, 0.92f, 0.75f, 0.60f, 0.45f};
    private static final String[] ALPHA_LABELS = {
            "100% (不透明)", "92% (默认)", "75%", "60%", "45%",
    };

    static void show(Host host) {
        Context ctx = host.getContext();
        ClockConfig config = new ClockConfig(ctx);
        float density = ctx.getResources().getDisplayMetrics().density;
        int pad = Math.round(20 * density);

        LinearLayout root = new LinearLayout(ctx);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(pad, Math.round(8 * density), pad, Math.round(8 * density));

        final AlertDialog[] dialogRef = new AlertDialog[1];

        // 窗口置顶 / 悬浮窗
        CheckBox cbTop = makeCheck(ctx, "悬浮窗置顶", host.isOverlayActive());
        cbTop.setOnCheckedChangeListener((buttonView, checked) -> {
            if (host.isOverlayMode()) {
                if (!checked) {
                    if (dialogRef[0] != null) {
                        dialogRef[0].dismiss();
                    }
                    host.requestOverlay(false);
                }
            } else if (checked) {
                if (dialogRef[0] != null) {
                    dialogRef[0].dismiss();
                }
                host.requestOverlay(true);
            }
        });
        root.addView(cbTop);

        // 整点语音报时
        CheckBox cbChime = makeCheck(ctx, "整点语音报时", config.isChime());
        cbChime.setOnCheckedChangeListener((buttonView, checked) -> config.setChime(checked));
        root.addView(cbChime);

        // 夜间免打扰
        CheckBox cbQuiet = makeCheck(ctx, "夜间免打扰 (23:00-07:00)", config.isQuietHours());
        cbQuiet.setOnCheckedChangeListener((buttonView, checked) -> config.setQuietHours(checked));
        root.addView(cbQuiet);

        // 试听
        Button btnTest = makeButton(ctx, "试听当前时间报时");
        btnTest.setOnClickListener(v -> host.getHourlyChime().testNow());
        root.addView(btnTest);

        // 透明度
        TextView alphaLabel = new TextView(ctx);
        alphaLabel.setText("透明度");
        alphaLabel.setTextSize(15);
        alphaLabel.setPadding(0, Math.round(10 * density), 0, 0);
        root.addView(alphaLabel);

        RadioGroup rg = new RadioGroup(ctx);
        rg.setOrientation(RadioGroup.VERTICAL);
        int[] ids = new int[ALPHA_VALUES.length];
        float cur = config.getAlpha();
        int checkedIdx = 0;
        float bestDiff = Float.MAX_VALUE;
        for (int i = 0; i < ALPHA_VALUES.length; i++) {
            RadioButton rb = new RadioButton(ctx);
            rb.setId(View.generateViewId());
            rb.setText(ALPHA_LABELS[i]);
            rb.setTextSize(15);
            rg.addView(rb);
            ids[i] = rb.getId();
            float diff = Math.abs(ALPHA_VALUES[i] - cur);
            if (diff < bestDiff) {
                bestDiff = diff;
                checkedIdx = i;
            }
        }
        rg.check(ids[checkedIdx]);
        rg.setOnCheckedChangeListener((group, checkedId) -> {
            for (int i = 0; i < ids.length; i++) {
                if (ids[i] == checkedId) {
                    config.setAlpha(ALPHA_VALUES[i]);
                    host.applyOpacity(ALPHA_VALUES[i]);
                    break;
                }
            }
        });
        root.addView(rg);

        // 退出
        Button btnExit = makeButton(ctx, "退出时钟");
        btnExit.setOnClickListener(v -> {
            if (dialogRef[0] != null) {
                dialogRef[0].dismiss();
            }
            host.exitApp();
        });
        LinearLayout.LayoutParams exitLp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        exitLp.topMargin = Math.round(12 * density);
        root.addView(btnExit, exitLp);

        ScrollView scroll = new ScrollView(ctx);
        scroll.addView(root);

        AlertDialog.Builder builder = new AlertDialog.Builder(
                ctx, android.R.style.Theme_DeviceDefault_Dialog_Alert);
        builder.setTitle("桌面时钟");
        builder.setView(scroll);
        builder.setPositiveButton("关闭", null);
        AlertDialog dialog = builder.create();
        if (host.isOverlayMode() && dialog.getWindow() != null) {
            dialog.getWindow().setType(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY);
        }
        dialogRef[0] = dialog;
        dialog.show();
    }

    private static CheckBox makeCheck(Context ctx, String text, boolean checked) {
        CheckBox cb = new CheckBox(ctx);
        cb.setText(text);
        cb.setTextSize(15);
        cb.setChecked(checked);
        cb.setPadding(0, Math.round(6 * ctx.getResources().getDisplayMetrics().density), 0,
                Math.round(6 * ctx.getResources().getDisplayMetrics().density));
        return cb;
    }

    private static Button makeButton(Context ctx, String text) {
        Button b = new Button(ctx);
        b.setText(text);
        b.setAllCaps(false);
        b.setTextSize(15);
        b.setTypeface(Typeface.create("sans-serif", Typeface.NORMAL));
        return b;
    }

    private ClockMenu() {
    }
}
