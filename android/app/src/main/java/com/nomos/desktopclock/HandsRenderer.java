package com.nomos.desktopclock;

/**
 * 2. 指针逐像素渲染：移植自桌面版 desktop_clock.py 的 _draw_hand / _draw_lit_disc。
 *
 * 桌面版在 4x 超采样画布上按世界坐标计算顶光金属明暗，再用 LANCZOS 缩小。
 * 安卓版直接按显示分辨率做解析抗锯齿（SDF 覆盖率），保留同样的光照公式，
 * 配色参照 Omega Speedmaster Chronoscope 官方产品图（32933435102001）：
 * 指针为蓝钢深蓝色（针身中位 RGB(0,91,160)，暗部约 (0,55,120)，
 * 高光约 (119,153,197)）；中心轴帽为抛光钢银色（近 RGB(244,242,241)）。
 */
final class HandsRenderer {
    // 蓝钢指针查找表
    private static final float[] BLUE_SHADE = {0f, 55f, 120f};
    private static final float[] BLUE_LIGHT = {4f, 100f, 170f};
    private static final float[] BLUE_SPEC = {130f, 166f, 206f};
    private static final float[] BLUE_EDGE = {0f, 34f, 84f};
    private static final float[][] BLUE = buildBlueLut();

    // 银色轴帽查找表（中心帽抛光钢色）
    private static final float[] SHADE = {160f, 160f, 162f};
    private static final float[] LIGHT = {249f, 249f, 250f};
    private static final float[] SPEC = {255f, 255f, 254f};
    private static final float[] EDGE = {108f, 109f, 115f};
    private static final float[][] SILVER = buildSilverLut();

    private HandsRenderer() {
    }

    private static float[][] buildBlueLut() {
        float[][] lut = new float[256][3];
        for (int i = 0; i < 256; i++) {
            float t = i / 255f;
            if (t < 0.72f) {
                float f = Math.min(1f, t / 0.72f);
                for (int c = 0; c < 3; c++) {
                    lut[i][c] = BLUE_SHADE[c] + (BLUE_LIGHT[c] - BLUE_SHADE[c]) * f;
                }
            } else {
                float f = Math.min(1f, (t - 0.72f) / 0.28f);
                for (int c = 0; c < 3; c++) {
                    lut[i][c] = BLUE_LIGHT[c] + (BLUE_SPEC[c] - BLUE_LIGHT[c]) * f;
                }
            }
        }
        return lut;
    }

    private static int blueIndex(float t) {
        int idx = (int) (t * 255f + 0.5f);
        return idx < 0 ? 0 : Math.min(255, idx);
    }

    private static float[][] buildSilverLut() {
        float[][] lut = new float[256][3];
        for (int i = 0; i < 256; i++) {
            float t = i / 255f;
            if (t < 0.72f) {
                float f = Math.min(1f, t / 0.72f);
                for (int c = 0; c < 3; c++) {
                    lut[i][c] = SHADE[c] + (LIGHT[c] - SHADE[c]) * f;
                }
            } else {
                float f = Math.min(1f, (t - 0.72f) / 0.28f);
                for (int c = 0; c < 3; c++) {
                    lut[i][c] = LIGHT[c] + (SPEC[c] - LIGHT[c]) * f;
                }
            }
        }
        return lut;
    }

    private static int silverIndex(float t) {
        int idx = (int) (t * 255f + 0.5f);
        return idx < 0 ? 0 : Math.min(255, idx);
    }

    private static float clamp(float v, float lo, float hi) {
        return v < lo ? lo : (v > hi ? hi : v);
    }

    private static float clamp01(float v) {
        return v < 0f ? 0f : (v > 1f ? 1f : v);
    }

    private static int toByte(float v) {
        int i = (int) (v + 0.5f);
        return i < 0 ? 0 : Math.min(255, i);
    }

    /** 非预乘 ARGB 像素按 SrcOver 混合到缓冲区。 */
    static void blendPixel(int[] px, int idx, int sr, int sg, int sb, int sa) {
        if (sa <= 0) {
            return;
        }
        int dst = px[idx];
        int da = dst >>> 24;
        if (da == 0 || sa >= 255) {
            px[idx] = (sa << 24) | (sr << 16) | (sg << 8) | sb;
            return;
        }
        int inv = 255 - sa;
        int outA = sa + (da * inv + 127) / 255;
        int dr = (dst >> 16) & 255;
        int dg = (dst >> 8) & 255;
        int db = dst & 255;
        int outR = (sr * sa + (dr * da * inv) / 255 + outA / 2) / outA;
        int outG = (sg * sa + (dg * da * inv) / 255 + outA / 2) / outA;
        int outB = (sb * sa + (db * da * inv) / 255 + outA / 2) / outA;
        px[idx] = (outA << 24) | (Math.min(255, outR) << 16)
                | (Math.min(255, outG) << 8) | Math.min(255, outB);
    }

    /**
     * 绘制 NOMOS 式等宽直针（圆头 + 三角尾翼），固定顶光金属明暗。
     * 坐标单位均为 hands 位图的物理像素。
     */
    static void drawHand(int[] px, int n, float cx, float cy, double angle,
                         float length, float width, float tail, float scale,
                         float edgeWidth, boolean tailOutline) {
        float ux = (float) Math.cos(angle);
        float uy = (float) Math.sin(angle);
        float vx = -uy;
        float vy = ux;
        float hw = width * scale / 2f;
        float L = length * scale - hw;
        float T = tail * scale;
        float tailHw = hw * 0.78f;
        // 描边宽度按逻辑像素精确换算到显示分辨率（SDF 覆盖率自带 AA，无需 1px 下限；
        // 桌面版在 4x 超采样画布上 max(1.0, ...) 是为了配合整像素光栅化）
        float ew = edgeWidth * scale;
        float span = Math.max(1f, length * scale);

        // 只光栅化指针所在包围盒（4 个角点：a∈{-T, L+hw} × b∈{-hw, hw}）
        float minX = Float.POSITIVE_INFINITY;
        float maxX = Float.NEGATIVE_INFINITY;
        float minY = Float.POSITIVE_INFINITY;
        float maxY = Float.NEGATIVE_INFINITY;
        for (int i = 0; i < 4; i++) {
            float a = (i < 2) ? -T : (L + hw);
            float b = ((i & 1) == 0) ? -hw : hw;
            float x = cx + a * ux + b * vx;
            float y = cy + a * uy + b * vy;
            if (x < minX) minX = x;
            if (x > maxX) maxX = x;
            if (y < minY) minY = y;
            if (y > maxY) maxY = y;
        }
        int x0 = Math.max(0, (int) Math.floor(minX) - 1);
        int y0 = Math.max(0, (int) Math.floor(minY) - 1);
        int x1 = Math.min(n, (int) Math.ceil(maxX) + 1);
        int y1 = Math.min(n, (int) Math.ceil(maxY) + 1);
        if (x1 <= x0 || y1 <= y0) {
            return;
        }

        float ct = T / (float) Math.sqrt(T * T + tailHw * tailHw);
        // 内侧归零（tiHw<=0 / innerHw<=0）时 covInner 会退化，全部按描边色绘制
        float tiHw = tailHw - ew;
        float Ti = T - ew * 1.2f;
        float cti = Ti > 0f ? Ti / (float) Math.sqrt(Ti * Ti + tiHw * tiHw) : ct;
        if (tiHw < 0f) {
            tiHw = 0f;
        }
        if (Ti < 0f) {
            Ti = 0f;
        }
        float innerHw = hw - ew;

        for (int y = y0; y < y1; y++) {
            float dy = (y + 0.5f) - cy;
            int row = y * n;
            for (int x = x0; x < x1; x++) {
                float dx = (x + 0.5f) - cx;
                float a = dx * ux + dy * uy;
                float b = dx * vx + dy * vy;
                float absb = Math.abs(b);

                // 针身：a∈[0,L] 等宽矩形 + 针尖半圆
                // ew 极小或为负时（innerHw<=0）内侧归零：整根指针按描边色绘制，
                // 覆盖率只有外圈一份，避免出现 1px 下限把细针整个染成暗边
                float covBody = 0f;
                float covBodyIn = 0f;
                if (a >= 0f) {
                    float aClamp = a > L ? L : a;
                    float da = a - aClamp;
                    float dist = (float) Math.sqrt(da * da + b * b);
                    covBody = clamp01(hw + 0.5f - dist);
                    covBodyIn = clamp01(innerHw + 0.5f - dist);
                    if (covBodyIn > covBody) {
                        covBodyIn = covBody;
                    }
                }

                // 尾翼：顶点 (0, ±tailHw) 与 (-T, 0) 组成的三角形
                // 尾翼内侧同针身：innerT 半宽不足时归零，整片按描边色画
                float covTail;
                float covTailIn;
                {
                    float s = (a + T) / T;
                    float d1 = (absb - tailHw * s) * ct;
                    float sd = Math.max(d1, Math.max(a, -T - a));
                    covTail = clamp01(0.5f - sd);
                    if (tailOutline) {
                        float si = (a + Ti) / Ti;
                        float di = (absb - tiHw * si) * cti;
                        float sdi = Math.max(di, Math.max(a, -Ti - a));
                        covTailIn = clamp01(0.5f - sdi);
                        if (covTailIn > covTail) {
                            covTailIn = covTail;
                        }
                    } else {
                        covTailIn = covTail;
                    }
                }

                float covInside = Math.max(covBody, covTail);
                if (covInside <= 0.002f) {
                    continue;
                }
                float covInner = Math.max(covBodyIn, covTailIn);
                if (covInner > covInside) {
                    covInner = covInside;
                }

                // 固定顶光：p 沿世界竖直方向（上亮下暗），q 为针身横向朝上侧反光
                float p = clamp(-dy / span, -1f, 1f);
                float q = hw > 0f ? clamp(-vy * b / hw, -1f, 1f) : 0f;
                float t = clamp(0.55f + 0.32f * p + 0.55f * q, 0f, 1f);
                float[] blue = BLUE[blueIndex(t)];
                float r = blue[0];
                float g = blue[1];
                float bl = blue[2];

                // 阴影窄边：背光侧为深蓝暗边，受光侧过渡为蓝色高光，指针整体朝下时同步压暗
                float wEdge = (covInside - covInner) / covInside;
                if (wEdge > 0.001f) {
                    float qe = -vy * (b > 0f ? 1f : (b < 0f ? -1f : 0f));
                    float pe = clamp(0.9f + p, 0f, 1f);
                    float fe = (float) Math.pow(clamp(0.5f + 0.5f * qe, 0f, 1f), 1.4) * pe;
                    float er = BLUE_EDGE[0] + (BLUE_SPEC[0] - BLUE_EDGE[0]) * fe;
                    float eg = BLUE_EDGE[1] + (BLUE_SPEC[1] - BLUE_EDGE[1]) * fe;
                    float eb = BLUE_EDGE[2] + (BLUE_SPEC[2] - BLUE_EDGE[2]) * fe;
                    r = r * (1f - wEdge) + er * wEdge;
                    g = g * (1f - wEdge) + eg * wEdge;
                    bl = bl * (1f - wEdge) + eb * wEdge;
                }

                blendPixel(px, row + x, toByte(r), toByte(g), toByte(bl),
                        toByte(covInside * 255f));
            }
        }
    }

    /** 银色圆形轴帽：上亮下暗的金属渐变 + 可选窄描边（与蓝钢指针同图：中心帽为抛光钢色）。 */
    static void drawLitDisc(int[] px, int n, float cx, float cy, float r,
                            float edgeWidth, int edgeColor, float strength) {
        int x0 = Math.max(0, (int) Math.floor(cx - r) - 1);
        int y0 = Math.max(0, (int) Math.floor(cy - r) - 1);
        int x1 = Math.min(n, (int) Math.ceil(cx + r) + 1);
        int y1 = Math.min(n, (int) Math.ceil(cy + r) + 1);
        if (x1 <= x0 || y1 <= y0) {
            return;
        }
        int er = (edgeColor >> 16) & 255;
        int eg = (edgeColor >> 8) & 255;
        int eb = edgeColor & 255;
        float innerR = Math.max(0f, r - edgeWidth);
        float safeR = Math.max(r, 1f);
        for (int y = y0; y < y1; y++) {
            float dy = (y + 0.5f) - cy;
            int row = y * n;
            for (int x = x0; x < x1; x++) {
                float dx = (x + 0.5f) - cx;
                float dist = (float) Math.sqrt(dx * dx + dy * dy);
                float cov = clamp01(r + 0.5f - dist);
                if (cov <= 0.002f) {
                    continue;
                }
                float t = clamp(0.5f - strength * clamp(dy / safeR, -1f, 1f), 0f, 1f);
                float[] silver = SILVER[silverIndex(t)];
                float cr = silver[0];
                float cg = silver[1];
                float cb = silver[2];
                if (edgeWidth > 0f) {
                    float innerCov = clamp01(innerR + 0.5f - dist);
                    float wEdge = (cov - innerCov) / cov;
                    if (wEdge > 0f) {
                        cr = cr * (1f - wEdge) + er * wEdge;
                        cg = cg * (1f - wEdge) + eg * wEdge;
                        cb = cb * (1f - wEdge) + eb * wEdge;
                    }
                }
                blendPixel(px, row + x, toByte(cr), toByte(cg), toByte(cb), toByte(cov * 255f));
            }
        }
    }

    /** 中心销：银色圆面 + 可选细描边。 */
    static void drawPin(int[] px, int n, float cx, float cy, float r,
                        float outlineWidth, int fillColor, int outlineColor) {
        int x0 = Math.max(0, (int) Math.floor(cx - r) - 1);
        int y0 = Math.max(0, (int) Math.floor(cy - r) - 1);
        int x1 = Math.min(n, (int) Math.ceil(cx + r) + 1);
        int y1 = Math.min(n, (int) Math.ceil(cy + r) + 1);
        if (x1 <= x0 || y1 <= y0) {
            return;
        }
        int fr = (fillColor >> 16) & 255;
        int fg = (fillColor >> 8) & 255;
        int fb = fillColor & 255;
        int or = (outlineColor >> 16) & 255;
        int og = (outlineColor >> 8) & 255;
        int ob = outlineColor & 255;
        float innerR = Math.max(0f, r - outlineWidth);
        for (int y = y0; y < y1; y++) {
            float dy = (y + 0.5f) - cy;
            int row = y * n;
            for (int x = x0; x < x1; x++) {
                float dx = (x + 0.5f) - cx;
                float dist = (float) Math.sqrt(dx * dx + dy * dy);
                float cov = clamp01(r + 0.5f - dist);
                if (cov <= 0.002f) {
                    continue;
                }
                float cr = fr;
                float cg = fg;
                float cb = fb;
                if (outlineWidth > 0f) {
                    float innerCov = clamp01(innerR + 0.5f - dist);
                    float wEdge = (cov - innerCov) / cov;
                    if (wEdge > 0f) {
                        cr = cr * (1f - wEdge) + or * wEdge;
                        cg = cg * (1f - wEdge) + og * wEdge;
                        cb = cb * (1f - wEdge) + ob * wEdge;
                    }
                }
                blendPixel(px, row + x, toByte(cr), toByte(cg), toByte(cb), toByte(cov * 255f));
            }
        }
    }

    /**
     * 由指针层的 alpha 生成向下偏移的柔和投影（对应桌面版 GaussianBlur(1.2*SS) * 0.38）。
     * 用 3 次盒式模糊近似高斯模糊，只处理 alpha 通道。
     */
    static void makeShadow(int[] src, int[] dst, int[] tmpA, int[] tmpB, int n,
                           float scalePx, float strength) {
        int total = n * n;
        int[] a = tmpA;
        int[] tmp = tmpB;
        for (int i = 0; i < total; i++) {
            a[i] = src[i] >>> 24;
        }
        // 3 次可分离盒式模糊近似高斯（sigma≈1.2 逻辑像素）：
        // w = sqrt(12·sigma²/n + 1)，n=3
        float sigma = 1.2f * scalePx;
        int r = Math.max(1, Math.round(
                (float) ((Math.sqrt(4.0 * sigma * sigma + 1.0) - 1.0) / 2.0)));
        for (int pass = 0; pass < 3; pass++) {
            boxBlurH(a, tmp, n, r);
            boxBlurV(tmp, a, n, r);
        }
        int shadowColor = 0x1E2836; // 深蓝灰（蓝钢指针的投影）
        for (int i = 0; i < total; i++) {
            int sa = Math.min(255, Math.round(a[i] * strength));
            dst[i] = (sa << 24) | shadowColor;
        }
    }

    private static void boxBlurH(int[] src, int[] dst, int n, int r) {
        int win = 2 * r + 1;
        for (int y = 0; y < n; y++) {
            int row = y * n;
            int sum = 0;
            for (int i = -r; i <= r; i++) {
                int xi = i < 0 ? 0 : (i >= n ? n - 1 : i);
                sum += src[row + xi];
            }
            for (int x = 0; x < n; x++) {
                dst[row + x] = sum / win;
                int addX = x + r + 1;
                if (addX >= n) addX = n - 1;
                int subX = x - r;
                if (subX < 0) subX = 0;
                sum += src[row + addX] - src[row + subX];
            }
        }
    }

    private static void boxBlurV(int[] src, int[] dst, int n, int r) {
        int win = 2 * r + 1;
        for (int x = 0; x < n; x++) {
            int sum = 0;
            for (int i = -r; i <= r; i++) {
                int yi = i < 0 ? 0 : (i >= n ? n - 1 : i);
                sum += src[yi * n + x];
            }
            for (int y = 0; y < n; y++) {
                dst[y * n + x] = sum / win;
                int addY = y + r + 1;
                if (addY >= n) addY = n - 1;
                int subY = y - r;
                if (subY < 0) subY = 0;
                sum += src[addY * n + x] - src[subY * n + x];
            }
        }
    }
}
