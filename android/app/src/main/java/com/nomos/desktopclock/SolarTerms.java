package com.nomos.desktopclock;

import java.time.LocalDate;
import java.time.temporal.ChronoUnit;
import java.util.HashMap;
import java.util.Map;

/** 二十四节气：与桌面版 desktop_clock.py 相同的天文近似公式。 */
final class SolarTerms {
    static final String[] NAMES = {
            "小寒", "大寒", "立春", "雨水", "惊蛰", "春分", "清明", "谷雨",
            "立夏", "小满", "芒种", "夏至", "小暑", "大暑", "立秋", "处暑",
            "白露", "秋分", "寒露", "霜降", "立冬", "小雪", "大雪", "冬至",
    };
    private static final double[] C = {
            5.4055, 20.12, 4.6295, 19.4599, 6.3826, 21.4155, 5.59, 20.888,
            6.318, 21.86, 6.5, 22.2, 7.928, 23.65, 8.35, 23.95,
            8.44, 23.822, 9.098, 24.218, 8.218, 23.08, 7.9, 22.6,
    };
    private static final Map<LocalDate, String[]> CACHE = new HashMap<>();

    static LocalDate termDate(int year, int termIndex) {
        double dCoef = 0.2422;
        int y = year % 100;
        int day = (int) (y * dCoef + C[termIndex]) - (int) (y / 4);
        int month = termIndex / 2 + 1;
        return LocalDate.of(year, month, 1).plusDays(day - 1);
    }

    /** 返回 {节气名称, 距今天数}；今天恰好是节气日时天数为 0。 */
    static String[] next(LocalDate today) {
        String[] cached = CACHE.get(today);
        if (cached != null) {
            return cached;
        }
        LocalDate best = null;
        String bestName = null;
        for (int y = today.getYear(); y <= today.getYear() + 1; y++) {
            for (int idx = 0; idx < 24; idx++) {
                LocalDate d = termDate(y, idx);
                if (!d.isBefore(today) && (best == null || d.isBefore(best))) {
                    best = d;
                    bestName = NAMES[idx];
                }
            }
        }
        String[] result = {bestName, String.valueOf(ChronoUnit.DAYS.between(today, best))};
        if (CACHE.size() >= 8) {
            CACHE.clear();
        }
        CACHE.put(today, result);
        return result;
    }

    private SolarTerms() {
    }
}
