package com.nomos.desktopclock;

import android.content.Context;
import android.content.res.AssetManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.BlurMaskFilter;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.Rect;
import android.graphics.Typeface;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.time.LocalDate;

/**
 * 表盘静态底图渲染：移植自桌面版 desktop_clock.py 的 _render_static / _draw_date_block。
 *
 * 逻辑尺寸、几何半径、配色与字号与桌面版完全一致，按 SS=4 超采样渲染成
 * 1364x1280 的位图后，由 ClockView 缩放绘制到屏幕。
 */
final class ClockRenderer {
    // 视觉参数（逻辑像素），与桌面版保持一致
    static final int W = 341;
    static final int H = 320;
    static final int SS = 4;
    static final float CX = 160f;
    static final float CY = 160f;
    static final float CASE_R = 155.5f;
    static final float DIAL_R = 140f;

    private static final int COL_INK = Color.rgb(38, 38, 42);

    private final Context context;
    private final Typeface numTypeface;
    private final Typeface cjkTypeface;
    private Bitmap caseRing;
    private Bitmap crown;
    private Bitmap metalLug;
    private Bitmap bandLeft;
    private Bitmap bandRight;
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
        try (InputStream is = assets.open("metal_lug.png")) {
            metalLug = BitmapFactory.decodeStream(is);
        } catch (Exception ignored) {
        }
        try (InputStream is = assets.open("band_left.png")) {
            bandLeft = BitmapFactory.decodeStream(is);
        } catch (Exception ignored) {
        }
        try (InputStream is = assets.open("band_right.png")) {
            bandRight = BitmapFactory.decodeStream(is);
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

        // 2. 添加手表带和金属接口（根据 Nomos 设计）
        if (metalLug != null && bandLeft != null && bandRight != null) {
            // 金属表耳（连接表壳与表带）
            float lugWidth = metalLug.getWidth();
            float lugHeight = metalLug.getHeight();

            // 左侧表耳（精确对齐表壳边缘）
            float lugX = cx - CASE_R * SS - lugWidth / 2f;
            float lugY = cy - lugHeight / 2f;
            canvas.drawBitmap(metalLug, lugX, lugY, bmpPaint);

            // 右侧表耳（对称位置）
            lugX = cx + CASE_R * SS - lugWidth / 2f;
            canvas.drawBitmap(metalLug, lugX, lugY, bmpPaint);

            // 皮革表带（棕色，带缝线细节）
            float bandWidth = bandLeft.getWidth();
            float bandHeight = bandLeft.getHeight();

            // 左侧表带（从表耳延伸）
            float bandX = cx - CASE_R * SS - bandWidth / 2f - 45f;
            float bandY = cy - bandHeight / 2f;
            canvas.drawBitmap(bandLeft, bandX, bandY, bmpPaint);

            // 右侧表带（对称延伸）
            bandX = cx + CASE_R * SS - bandWidth / 2f + 45f;
            canvas.drawBitmap(bandRight, bandX, bandY, bmpPaint);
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
