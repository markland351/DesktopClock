package com.nomos.desktopclock;

import android.content.Context;
import android.content.SharedPreferences;

/** 时钟配置（对应桌面版的 ~/.win_desktop_clock.json）。 */
final class ClockConfig {
    private static final String NAME = "desktop_clock";
    private final SharedPreferences sp;

    ClockConfig(Context context) {
        sp = context.getApplicationContext().getSharedPreferences(NAME, Context.MODE_PRIVATE);
    }

    boolean isChime() {
        return sp.getBoolean("chime", true);
    }

    void setChime(boolean value) {
        sp.edit().putBoolean("chime", value).apply();
    }

    boolean isQuietHours() {
        return sp.getBoolean("quiet_hours", true);
    }

    void setQuietHours(boolean value) {
        sp.edit().putBoolean("quiet_hours", value).apply();
    }

    float getAlpha() {
        return sp.getFloat("alpha", 0.92f);
    }

    void setAlpha(float value) {
        sp.edit().putFloat("alpha", Math.max(0f, Math.min(1f, value))).apply();
    }

    boolean isOverlayEnabled() {
        return sp.getBoolean("overlay", false);
    }

    void setOverlayEnabled(boolean value) {
        sp.edit().putBoolean("overlay", value).apply();
    }

    int getOverlayX() {
        return sp.getInt("overlay_x", Integer.MIN_VALUE);
    }

    int getOverlayY() {
        return sp.getInt("overlay_y", Integer.MIN_VALUE);
    }

    void setOverlayPos(int x, int y) {
        sp.edit().putInt("overlay_x", x).putInt("overlay_y", y).apply();
    }

    boolean isHintShown() {
        return sp.getBoolean("hint_shown", false);
    }

    void setHintShown() {
        sp.edit().putBoolean("hint_shown", true).apply();
    }
}
