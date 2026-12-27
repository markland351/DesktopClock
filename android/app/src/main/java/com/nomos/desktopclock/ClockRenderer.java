package com.nomos.desktopclock;

import android.content.Context;
import android.content.res.AssetManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.BlurMaskFilter;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.DashPathEffect;
import android.graphics.LinearGradient;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.RadialGradient;
import android.graphics.Rect;
import android.graphics.RectF;
import android.graphics.Shader;
import android.graphics.Typeface;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;
import java.util.Random;

/**
 * 表盘静态底图渲染：移植自桌面版 desktop_clock.py 的 _render_static / _draw_date_block。
 *
 * 逻辑尺寸、几何半径、配色与字号与桌面版完全一致，按 SS=4 超采样渲染成
 * 1364x1280 的位图后，由 ClockView 缩放绘制到屏幕。
 */
final class ClockRenderer {
    // 视觉参数（逻辑像素），与桌面版保持一致；H/CY 向上下扩展以容纳表带
    static final int W = 341;
    static final int H = 560;
    static final int SS = 4;
    static final float CX = 160f;
    static final float CY = 280f;
    static final float CASE_R = 155.5f;
    static final float DIAL_R = 140f;

    // 表带与金属表耳几何（逻辑像素），参照 Tangente gold neomatik doré 官方图
    // （nomos-glashuette.com，「Tangente gold neomatik doré」，深棕皮带 + 金质线状表耳）
    private static final float STRAP_HALF = 84f;   // 表带半宽（带宽约 168，约为表壳直径 54%）
    private static final float LUG_W = 15.5f;      // 金质线状表耳宽度
    private static final float TIP_R = 30f;        // 带尾圆角半径
    private static final float TIP_TOP_Y = 21f;    // 上带尾顶端（带尾翻在表耳之上）
    private static final float TIP_BOT_Y = 112f;   // 上带尾翻折下缘（之下是背层带身）
    private static final float LUG_END_Y = 82f;    // 上表耳顶端
    private static final float LUG_UNDER_Y = 180f; // 上表耳伸入表壳之下（被表壳盖住）
    private static final float BOT_BACK_Y0 = 400f; // 下背层带身起点（表壳下缘附近）
    private static final float BOT_BACK_Y1 = 480f; // 下背层带身末端（被下带身盖住）
    private static final float BOT_FRONT_Y = 440f; // 下带身翻折上缘
    private static final float BOT_TIP_Y = 542f;   // 下带尾末端

    private static final int COL_INK = Color.rgb(38, 38, 42);

    private final Context context;
    private final Typeface numTypeface;
    private final Typeface cjkTypeface;
    private Bitmap caseRing;
    private Bitmap crown;
    private float crownLeft = 149.203125f;
    private float crownTop = -26.122448979591837f;

    ClockRenderer(Context context) {
        this.context = context.getApplicationContext();
        this.numTypeface = this.context.getResources().getFont(R.font.barlow_semi_condensed_light);
        this.cjkTypeface = Typeface.create("sans-serif", Typeface.NORMAL);
        loadAssets();
    }

    private void loadAssets() {
        AssetManager assets = context.getAssets();
        try (InputStream is = assets.open("case_ring.png")) {
            caseRing = BitmapFactory.decodeStream(is);
        } catch (Exception ignored) {
        }
        try (InputStream is = assets.open("crown.png")) {
            crown = BitmapFactory.decodeStream(is);
        } catch (Exception ignored) {
        }
        try (InputStream is = assets.open("geometry.json")) {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int len;
            while ((len = is.read(buf)) > 0) {
                bos.write(buf, 0, len);
            }
            JSONObject geo = new JSONObject(new String(bos.toByteArray(), StandardCharsets.UTF_8));
            crownLeft = (float) geo.optDouble("crown_left_logical", crownLeft);
            crownTop = (float) geo.optDouble("crown_top_logical", crownTop);
        } catch (Exception ignored) {
        }
    }

    private static int mix(int a, int b, float t) {
        return Math.round(a + (b - a) * t);
    }

    private static Paint fillPaint(int color) {
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setStyle(Paint.Style.FILL);
        p.setColor(color);
        return p;
    }

    private static Paint strokePaint(int color, float width) {
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeCap(Paint.Cap.BUTT);
        p.setColor(color);
        p.setStrokeWidth(width);
        return p;
    }

    private static Paint textPaint(Typeface tf, float sizePx, int color) {
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setTypeface(tf);
        p.setTextSize(sizePx);
        p.setColor(color);
        p.setSubpixelText(true);
        return p;
    }

    /**
     * 按字符逐个绘制带字距的文本，并按实际字形外框做视觉居中（对应 spaced_text_centered）。
     */
    static void spacedTextCentered(Canvas canvas, Paint paint, float centerX, float centerY,
                                   String text, float spacing) {
        if (text == null || text.isEmpty()) {
            return;
        }
        int n = text.length();
        float[] xs = new float[n];
        float x = 0f;
        float left = Float.POSITIVE_INFINITY;
        float top = Float.POSITIVE_INFINITY;
        float right = Float.NEGATIVE_INFINITY;
        float bottom = Float.NEGATIVE_INFINITY;
        Rect r = new Rect();
        for (int i = 0; i < n; i++) {
            String ch = text.substring(i, i + 1);
            paint.getTextBounds(ch, 0, ch.length(), r);
            xs[i] = x;
            left = Math.min(left, x + r.left);
            top = Math.min(top, r.top);
            right = Math.max(right, x + r.right);
            bottom = Math.max(bottom, r.bottom);
            x += paint.measureText(ch) + spacing;
        }
        float drawX = centerX - (left + right) / 2f;
        float baselineY = centerY - (top + bottom) / 2f;
        for (int i = 0; i < n; i++) {
            String ch = text.substring(i, i + 1);
            canvas.drawText(ch, xs[i] + drawX, baselineY, paint);
        }
    }

    /** 渲染某一天的完整静态底图（1364x1280 ARGB）。 */
    Bitmap renderStatic(LocalDate today) {
        int width = W * SS;
        int height = H * SS;
        float cx = CX * SS;
        float cy = CY * SS;
        float rDial = DIAL_R * SS;

        Bitmap img = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(img);
        Paint bmpPaint = new Paint(Paint.ANTI_ALIAS_FLAG | Paint.FILTER_BITMAP_FLAG);

        // 0. 表带与金质线状表耳（NOMOS Tangente 官方图：深棕皮带穿在两侧金色
        //    线状表耳之间，上带尾翻在表耳上方、下带身从折角处向下延伸）
        drawStrapAssembly(canvas, cx, cy, SS);

        // 1. 实物金壳（已由桌面版 _polish_case_ring 打磨并预生成在 assets 中）， clipped to perfect circle
        if (caseRing != null) {
            int saveCount = canvas.save();
            Path clipPath = new Path();
            clipPath.addCircle(cx, cy, CASE_R * SS, Path.Direction.CW);
            canvas.clipPath(clipPath);

            canvas.drawBitmap(caseRing,
                    cx - caseRing.getWidth() / 2f,
                    cy - caseRing.getHeight() / 2f, bmpPaint);

            canvas.restoreToCount(saveCount);
        }

        // 2. 银白表盘：中心略亮、边缘微暗的径向渐变
        Paint fill = new Paint(Paint.ANTI_ALIAS_FLAG);
        fill.setStyle(Paint.Style.FILL);
        int cCenterR = 251, cCenterG = 251, cCenterB = 252;
        int cEdgeR = 233, cEdgeG = 234, cEdgeB = 236;
        int rings = 90;
        for (int k = rings; k >= 1; k--) {
            float f = k / (float) rings;
            float r = rDial * f;
            float t = (float) Math.pow(f, 1.6);
            fill.setColor(Color.rgb(
                    mix(cCenterR, cEdgeR, t),
                    mix(cCenterG, cEdgeG, t),
                    mix(cCenterB, cEdgeB, t)));
            canvas.drawCircle(cx, cy, r, fill);
        }

        // 3. 外圈分钟轨刻度
        Paint tick = new Paint(Paint.ANTI_ALIAS_FLAG);
        tick.setStyle(Paint.Style.STROKE);
        tick.setStrokeCap(Paint.Cap.BUTT);
        tick.setColor(COL_INK);
        for (int m = 0; m < 60; m++) {
            double ang = Math.toRadians(m * 6 - 90);
            boolean isFive = (m % 5 == 0);
            float rOut = 132.5f * SS;
            float rIn = (isFive ? 126.0f : 129.2f) * SS;
            float w = Math.max(1, Math.round((isFive ? 1.45f : 0.85f) * SS));
            tick.setStrokeWidth(w);
            canvas.drawLine(
                    cx + (float) (rIn * Math.cos(ang)), cy + (float) (rIn * Math.sin(ang)),
                    cx + (float) (rOut * Math.cos(ang)), cy + (float) (rOut * Math.sin(ang)),
                    tick);
        }

        // 4. 瘦长阿拉伯数字（12 / 2 / 4 / 8 / 10）与整点条形时标（1/3/5/7/9/11）
        float numSize = 33f * SS;
        float rNum = 108f * SS;
        int[] numHours = {12, 2, 4, 8, 10};
        int[] barHours = {1, 3, 5, 7, 9, 11};
        Path[] barPaths = new Path[barHours.length];
        float[] barPos = new float[barHours.length * 2];
        for (int i = 0; i < barHours.length; i++) {
            double ang = Math.toRadians(barHours[i] * 30 - 90);
            float ux = (float) Math.cos(ang);
            float uy = (float) Math.sin(ang);
            float vx = -uy;
            float vy = ux;
            float r1 = 102.0f * SS;
            float r2 = 118.0f * SS;
            float hw = 1.25f * SS;
            Path path = new Path();
            path.moveTo(cx + r1 * ux - hw * vx, cy + r1 * uy - hw * vy);
            path.lineTo(cx + r2 * ux - hw * vx, cy + r2 * uy - hw * vy);
            path.lineTo(cx + r2 * ux + hw * vx, cy + r2 * uy + hw * vy);
            path.lineTo(cx + r1 * ux + hw * vx, cy + r1 * uy + hw * vy);
            path.close();
            barPaths[i] = path;
        }
        float[] numPos = new float[numHours.length * 2];
        for (int i = 0; i < numHours.length; i++) {
            double ang = Math.toRadians(numHours[i] * 30 - 90);
            numPos[i * 2] = cx + rNum * (float) Math.cos(ang);
            numPos[i * 2 + 1] = cy + rNum * (float) Math.sin(ang);
        }

        // 数字与时标的柔和投影（右下偏移 + 轻微模糊），呈现微凸起的浮印效果
        Bitmap emboss = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888);
        Canvas ec = new Canvas(emboss);
        Paint shadow = new Paint(Paint.ANTI_ALIAS_FLAG);
        shadow.setColor(Color.argb(80, 64, 62, 58));
        shadow.setMaskFilter(new BlurMaskFilter(0.3f * SS, BlurMaskFilter.Blur.NORMAL));
        Paint textShadow = new Paint(shadow);
        textShadow.setTypeface(numTypeface);
        textShadow.setTextSize(numSize);
        textShadow.setSubpixelText(true);
        float sdx = 0.55f * SS;
        float sdy = 0.70f * SS;
        for (int i = 0; i < numHours.length; i++) {
            spacedTextCentered(ec, textShadow, numPos[i * 2] + sdx, numPos[i * 2 + 1] + sdy,
                    String.valueOf(numHours[i]), 0f);
        }
        ec.translate(sdx, sdy);
        for (Path path : barPaths) {
            ec.drawPath(path, shadow);
        }
        canvas.drawBitmap(emboss, 0, 0, null);
        emboss.recycle();

        // 数字本体
        Paint numPaint = textPaint(numTypeface, numSize, COL_INK);
        for (int i = 0; i < numHours.length; i++) {
            spacedTextCentered(canvas, numPaint, numPos[i * 2], numPos[i * 2 + 1],
                    String.valueOf(numHours[i]), 0f);
        }
        Paint barPaint = fillPaint(COL_INK);
        for (Path path : barPaths) {
            canvas.drawPath(path, barPaint);
        }

        // 5. 六点位小秒盘（微凹银白底 + 细刻度）
        float subCx = cx;
        float subCy = (CY + 59) * SS;
        float subR = 27.5f * SS;
        for (int k = 40; k >= 1; k--) {
            float f = k / 40f;
            float r = subR * f;
            float t = (float) Math.pow(f, 1.8);
            fill.setColor(Color.rgb(
                    Math.round(252 + (238 - 252) * t),
                    Math.round(252 + (239 - 252) * t),
                    Math.round(253 + (241 - 253) * t)));
            canvas.drawCircle(subCx, subCy, r, fill);
        }
        Paint outline = new Paint(Paint.ANTI_ALIAS_FLAG);
        outline.setStyle(Paint.Style.STROKE);
        outline.setColor(Color.rgb(192, 193, 195));
        float ow1 = Math.max(1, (int) (0.9f * SS));
        outline.setStrokeWidth(ow1);
        canvas.drawCircle(subCx, subCy, subR - ow1 / 2f, outline);
        float innerHi = subR - 1.6f * SS;
        float ow2 = Math.max(1, (int) (0.6f * SS));
        outline.setColor(Color.rgb(253, 253, 254));
        outline.setStrokeWidth(ow2);
        canvas.drawCircle(subCx, subCy, innerHi - ow2 / 2f, outline);

        Paint subTick = new Paint(Paint.ANTI_ALIAS_FLAG);
        subTick.setStyle(Paint.Style.STROKE);
        subTick.setStrokeCap(Paint.Cap.BUTT);
        subTick.setColor(Color.rgb(62, 62, 66));
        for (int s = 0; s < 60; s++) {
            double ang = Math.toRadians(s * 6 - 90);
            boolean is5 = (s % 5 == 0);
            float rOut = subR - 2.6f * SS;
            float rIn = subR - (is5 ? 6.6f : 4.2f) * SS;
            float w = Math.max(1, Math.round((is5 ? 1.15f : 0.62f) * SS));
            subTick.setStrokeWidth(w);
            canvas.drawLine(
                    subCx + (float) (rIn * Math.cos(ang)), subCy + (float) (rIn * Math.sin(ang)),
                    subCx + (float) (rOut * Math.cos(ang)), subCy + (float) (rOut * Math.sin(ang)),
                    subTick);
        }

        // 6. 日期与节气倒计时两行文字
        String dateTxt = today.getMonthValue() + "月" + today.getDayOfMonth() + "日 周"
                + "一二三四五六日".charAt(today.getDayOfWeek().getValue() - 1);
        String[] jq = SolarTerms.next(today);
        String jqTxt = "下一个节气" + jq[0] + "还有" + jq[1] + "天";
        drawDateBlock(canvas, cx, dateTxt, jqTxt);

        // 7. 表冠（拨轮）：实物提取素材，按 geometry.json 落位
        if (crown != null) {
            int left = Math.round((CX + crownLeft) * SS);
            int top = Math.round((CY + crownTop) * SS);
            canvas.drawBitmap(crown, left, top, bmpPaint);
        }
        return img;
    }

    // ------------------------------------------------------------ 表带与金质线状表耳

    /**
     * 绘制表带总成（深棕皮革带 + 两侧金质线状表耳），参照
     * Tangente gold neomatik doré 官方产品图：
     * 上段是带尾（圆角、绕缘缝线），翻在表耳之上、表壳之前；
     * 上带尾之下与下带身之上各有一段处于阴影中的背层带身；
     * 两侧金质表耳竖直贴合带边、末端被金壳盖住。
     * 全部画在金壳之前，与表壳重叠的部分由后续绘制的金壳盖住。
     */
    private void drawStrapAssembly(Canvas canvas, float cx, float cy, float ss) {
        float half = STRAP_HALF * ss;
        float left = cx - half;
        float right = cx + half;

        // -- 1. 背层带身（阴影中的带段，颜色更深） --
        drawLeatherRect(canvas, left, right,
                (TIP_BOT_Y - 22f) * ss, 158f * ss, ss, true);
        drawLeatherRect(canvas, left, right,
                BOT_BACK_Y0 * ss, BOT_BACK_Y1 * ss, ss, true);

        // -- 2. 表壳投在带身上的柔和阴影（沿壳缘的环形渐变，只落在带身范围内） --
        Path shadowClip = new Path();
        shadowClip.addRect(left, 0f, right, 158f * ss, Path.Direction.CW);
        shadowClip.addRect(left, BOT_BACK_Y0 * ss, right, H * ss, Path.Direction.CW);
        int sc = canvas.save();
        canvas.clipPath(shadowClip);
        float rOut = (CASE_R + 17f) * ss;
        Paint caseShadow = new Paint(Paint.ANTI_ALIAS_FLAG);
        caseShadow.setShader(new RadialGradient(cx, cy, rOut,
                new int[]{0x00000000, 0x6E000000, 0x00000000},
                new float[]{(CASE_R - 1f) / (CASE_R + 17f), (CASE_R + 2.5f) / (CASE_R + 17f), 1f},
                Shader.TileMode.CLAMP));
        canvas.drawCircle(cx, cy, rOut, caseShadow);
        canvas.restoreToCount(sc);

        // -- 3. 上带尾（圆角带尾、绕缘缝线，翻在表耳与表壳之前） --
        Path tipTop = roundedPath(left, TIP_TOP_Y * ss, right, TIP_BOT_Y * ss,
                TIP_R * ss, TIP_R * ss, 0f, 0f);
        drawLeatherShape(canvas, tipTop, cx, ss, true);
        // 缝线：沿带尾轮廓内缩一圈的虚线
        Paint stitch = stitchPaint(ss);
        canvas.drawPath(roundedPath(left + 8f * ss, (TIP_TOP_Y + 8f) * ss,
                right - 8f * ss, (TIP_BOT_Y - 6f) * ss,
                (TIP_R - 8f) * ss, (TIP_R - 8f) * ss, 0f, 0f), stitch);
        // 带尾翻折下缘投在背层带身上的阴影
        Paint foldShadow = new Paint(Paint.ANTI_ALIAS_FLAG);
        foldShadow.setShader(new LinearGradient(0f, TIP_BOT_Y * ss, 0f, (TIP_BOT_Y + 16f) * ss,
                new int[]{0x8C000000, 0x00000000}, new float[]{0f, 1f}, Shader.TileMode.CLAMP));
        canvas.drawRect(left, TIP_BOT_Y * ss, right, (TIP_BOT_Y + 16f) * ss, foldShadow);

        // -- 4. 下带身（从折角处向下延伸的带尾，圆角 + 绕缘缝线） --
        Path tipBot = roundedPath(left, BOT_FRONT_Y * ss, right, BOT_TIP_Y * ss,
                0f, 0f, TIP_R * ss, TIP_R * ss);
        canvas.save();
        canvas.clipPath(tipBot);
        drawLeatherShape(canvas, tipBot, cx, ss, true);
        // 折角受光亮带 + 折痕
        Paint foldHi = new Paint(Paint.ANTI_ALIAS_FLAG);
        foldHi.setShader(new LinearGradient(0f, (BOT_FRONT_Y + 5f) * ss, 0f, (BOT_FRONT_Y + 20f) * ss,
                new int[]{0x3CFFE8C8, 0x00FFE8C8}, new float[]{0f, 1f}, Shader.TileMode.CLAMP));
        canvas.drawRect(left, (BOT_FRONT_Y + 5f) * ss, right, (BOT_FRONT_Y + 20f) * ss, foldHi);
        canvas.restore();
        // 折角上缘的窄暗折痕
        Paint crease = new Paint(Paint.ANTI_ALIAS_FLAG);
        crease.setShader(new LinearGradient(0f, (BOT_FRONT_Y + 1f) * ss, 0f, (BOT_FRONT_Y + 6f) * ss,
                new int[]{0x5A000000, 0x00000000}, new float[]{0f, 1f}, Shader.TileMode.CLAMP));
        canvas.drawRect(left, (BOT_FRONT_Y + 1f) * ss, right, (BOT_FRONT_Y + 6f) * ss, crease);
        canvas.drawPath(roundedPath(left + 8f * ss, (BOT_FRONT_Y + 14f) * ss,
                right - 8f * ss, (BOT_TIP_Y - 8f) * ss,
                0f, 0f, (TIP_R - 8f) * ss, (TIP_R - 8f) * ss), stitch);

        // -- 5. 金质线状表耳：带身两侧各一，末端伸入表壳之下由金壳盖住；
        //    表耳与皮带交叠处先铺一条柔和亮金过渡带，再画表耳，避免硬接缝
        Paint seam = new Paint(Paint.ANTI_ALIAS_FLAG);
        seam.setShader(new LinearGradient(
                cx - (STRAP_HALF + 6f) * ss, 0f, cx - STRAP_HALF * ss, 0f,
                new int[]{0x00B98F52, 0x66B98F52}, new float[]{0f, 1f}, Shader.TileMode.CLAMP));
        canvas.drawRect(cx - (STRAP_HALF + 6f) * ss, (TIP_BOT_Y + 6f) * ss,
                cx - STRAP_HALF * ss, LUG_UNDER_Y * ss, seam);
        Paint seamR = new Paint(Paint.ANTI_ALIAS_FLAG);
        seamR.setShader(new LinearGradient(
                cx + STRAP_HALF * ss, 0f, cx + (STRAP_HALF + 6f) * ss, 0f,
                new int[]{0x66B98F52, 0x00B98F52}, new float[]{0f, 1f}, Shader.TileMode.CLAMP));
        canvas.drawRect(cx + STRAP_HALF * ss, (TIP_BOT_Y + 6f) * ss,
                cx + (STRAP_HALF + 6f) * ss, LUG_UNDER_Y * ss, seamR);
        drawLugBar(canvas, cx, ss, true, true);
        drawLugBar(canvas, cx, ss, false, true);
        drawLugBar(canvas, cx, ss, true, false);
        drawLugBar(canvas, cx, ss, false, false);
    }

    /** 两侧金质表耳中的一根。isTop：上/下；isLeft：左/右。 */
    private void drawLugBar(Canvas canvas, float cx, float ss, boolean isLeft, boolean isTop) {
        float w = LUG_W * ss;
        float x0 = isLeft ? cx - (STRAP_HALF + LUG_W) * ss : cx + STRAP_HALF * ss;
        float y0 = (isTop ? LUG_END_Y : H - LUG_UNDER_Y) * ss;
        float y1 = (isTop ? LUG_UNDER_Y : H - LUG_END_Y) * ss;

        // 金属光泽：水平多段渐变，光从左上方来，右侧表耳镜像；
        // 与 sam.jpg 对齐：外缘暗边 (43,28,25) → 暗金 → 中金 (170,131,66) →
        // 高光 (248,220,180) → 暖金 (174,129,70)，向带身一侧过渡为柔和亮金
        int[] base = {
                0xFF2B1C19,   // 外缘暗边（贴近照片 (43,28,25)）
                0xFF8F6A2C,   // 暗金过渡
                0xFFAA8542,   // 中金（贴近照片 (170,131,66)）
                0xFFF0D9A0,   // 高光（贴近照片 (248,220,180)）
                0xFFC5A05C,   // 暖金（贴近照片 (174,129,70)）
                0xFFB98F52,   // 向皮带过渡的柔和亮金
        };
        int[] colors = isLeft ? base : new int[]{base[5], base[4], base[3], base[2], base[1], base[0]};
        Paint gold = new Paint(Paint.ANTI_ALIAS_FLAG);
        gold.setShader(new LinearGradient(x0, 0f, x0 + w, 0f,
                colors, new float[]{0f, 0.2f, 0.42f, 0.58f, 0.8f, 1f}, Shader.TileMode.CLAMP));
        float r = 2.5f * ss;
        float[] radii = isTop
                ? new float[]{r, r, r, r, 0, 0, 0, 0}
                : new float[]{0, 0, 0, 0, r, r, r, r};
        RectF rect = new RectF(x0, y0, x0 + w, y1);
        Path path = new Path();
        path.addRoundRect(rect, radii, Path.Direction.CW);
        canvas.drawPath(path, gold);
        // 勾边 + 内侧穿带槽的暗线
        Paint edge = strokePaint(0x4C000000, Math.max(1f, 0.8f * ss));
        canvas.drawPath(path, edge);
        float slotX = isLeft ? x0 + w - 1.6f * ss : x0 + 1.6f * ss;
        canvas.drawLine(slotX, y0 + 4f * ss, slotX, y1 - 4f * ss,
                strokePaint(0x5A000000, Math.max(1f, 1.2f * ss)));
    }

    /** 平矩形带身：皮革横向柱面渐变 + 细微皮纹。dark=true 时用背层深色。 */
    private void drawLeatherRect(Canvas canvas, float left, float right,
                                 float top, float bottom, float ss, boolean dark) {
        RectF rect = new RectF(left, top, right, bottom);
        Path path = new Path();
        path.addRect(rect, Path.Direction.CW);
        drawLeatherShape(canvas, path, (left + right) / 2f, ss, !dark);
    }

    /** 在给定形状内填充皮革材质（横向柱面渐变 + 皮纹），光从左上来。 */
    private void drawLeatherShape(Canvas canvas, Path shape, float cx, float ss, boolean lit) {
        RectF bounds = new RectF();
        shape.computeBounds(bounds, true);
        // 参照 sam.jpg（Tangente gold neomatik doré 实物）：皮带为中暖棕，
        // 中心受光提亮，两侧向暗棕过渡，最外缘压暗汇入金色表耳
        int[] cols = lit
                ? new int[]{0xFF241A15, 0xFF3E2B23, 0xFF5B433C, 0xFF534036, 0xFF3A2820, 0xFF20150F}
                : new int[]{0xFF1A110C, 0xFF30211A, 0xFF3E2B23, 0xFF2C1D16, 0xFF170E09};
        float[] pos = lit
                ? new float[]{0f, 0.18f, 0.42f, 0.62f, 0.85f, 1f}
                : new float[]{0f, 0.3f, 0.55f, 0.8f, 1f};
        Paint leather = new Paint(Paint.ANTI_ALIAS_FLAG);
        leather.setShader(new LinearGradient(bounds.left, 0f, bounds.right, 0f,
                cols, pos, Shader.TileMode.CLAMP));
        int sc = canvas.save();
        canvas.clipPath(shape);
        canvas.drawRect(bounds, leather);

        // 细微皮革纹理：低透明度的横向噪线
        Random rnd = new Random(0x51C0C4L);
        Paint grain = new Paint();
        for (float yy = bounds.top; yy < bounds.bottom; yy += 2f * ss) {
            if (rnd.nextInt(3) == 0) {
                continue;
            }
            int a = 4 + rnd.nextInt(9);
            grain.setColor(rnd.nextBoolean() ? Color.argb(a, 0, 0, 0) : Color.argb(a, 255, 226, 190));
            canvas.drawRect(bounds.left, yy, bounds.right, yy + ss * 0.9f, grain);
        }
        canvas.restoreToCount(sc);
    }

    /** 带缘缝线画笔：浅棕蠟线、手工缝线般的虚线。 */
    private static Paint stitchPaint(float ss) {
        Paint p = new Paint(Paint.ANTI_ALIAS_FLAG);
        p.setStyle(Paint.Style.STROKE);
        p.setStrokeWidth(Math.max(1f, 1.9f * ss));
        p.setColor(0xFFB98A55);
        p.setPathEffect(new DashPathEffect(new float[]{4.2f * ss, 3.6f * ss}, 0f));
        p.setStrokeCap(Paint.Cap.ROUND);
        return p;
    }

    /** 四角半径分别指定的圆角矩形路径（顺序：左上、右上、右下、左下）。 */
    private static Path roundedPath(float left, float top, float right, float bottom,
                                    float rtl, float rtr, float rbr, float rbl) {
        Path path = new Path();
        path.addRoundRect(new RectF(left, top, right, bottom),
                new float[]{rtl, rtl, rtr, rtr, rbr, rbr, rbl, rbl},
                Path.Direction.CW);
        return path;
    }

    private void drawDateBlock(Canvas canvas, float cx, String dateTxt, String jieqiTxt) {
        Paint datePaint = textPaint(cjkTypeface, 11.5f * SS, Color.rgb(48, 48, 52));
        Paint jieqiPaint = textPaint(cjkTypeface, 8.3f * SS, Color.rgb(150, 120, 46));
        float dateSpacing = 1.2f * SS;
        float jieqiSpacing = 0.5f * SS;

        float lineGap = 13.5f * SS;
        float blockCenterY = (CY - 50 + DIAL_R * 0.1f) * SS;

        float dateCenterY = blockCenterY - lineGap / 2f;
        // “下一个节气…”整行向下移动其字形高度的 1/3
        Rect jqBounds = new Rect();
        jieqiPaint.getTextBounds(jieqiTxt, 0, jieqiTxt.length(), jqBounds);
        float jieqiH = jqBounds.bottom - jqBounds.top;
        float jieqiCenterY = blockCenterY + lineGap / 2f + jieqiH / 3f;

        spacedTextCentered(canvas, datePaint, cx, dateCenterY, dateTxt, dateSpacing);
        spacedTextCentered(canvas, jieqiPaint, cx, jieqiCenterY, jieqiTxt, jieqiSpacing);
    }
}
