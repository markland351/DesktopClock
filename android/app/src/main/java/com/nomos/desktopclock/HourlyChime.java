package com.nomos.desktopclock;

import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;

/** 整点报时调度：与桌面版 tick() 中的判定逻辑一致。 */
final class HourlyChime {
    private static final DateTimeFormatter FMT = DateTimeFormatter.ofPattern("yyyyMMdd");

    // 共享时间戳：应用与悬浮窗服务交替启停时沿用同一份“已播报”标记，
    // 避免两个实例各自持有 key 导致同一小时重复报时
    private static volatile long lastAnnouncedEpochHour = -1;

    private final ClockConfig config;
    private final ChimePlayer player;

    HourlyChime(ClockConfig config, ChimePlayer player) {
        this.config = config;
        this.player = player;
        LocalDateTime now = LocalDateTime.now();
        lastAnnouncedEpochHour = epochHour(now);
    }

    private static long epochHour(LocalDateTime now) {
        return now.toLocalDate().toEpochDay() * 24 + now.getHour();
    }

    private static String key(LocalDateTime now) {
        return now.toLocalDate().format(FMT) + "#" + now.getHour();
    }

    void onFrame(LocalDateTime now) {
        onTick(now);
    }

    /** 供时钟组件与独立定时器（息屏时兜底）共同调用的报时判定入口。 */
    void onTick(LocalDateTime now) {
        if (!config.isChime()) {
            return;
        }
        long eh = epochHour(now);
        if (eh != lastAnnouncedEpochHour && now.getMinute() < 2) {
            lastAnnouncedEpochHour = eh;
            boolean inQuiet = config.isQuietHours() && (now.getHour() >= 23 || now.getHour() < 7);
            if (!inQuiet) {
                player.announce(ChimePlayer.buildSpeechText(now, true));
            }
        }
    }

    void testNow() {
        player.announce(ChimePlayer.buildSpeechText(LocalDateTime.now(), false));
    }
}
