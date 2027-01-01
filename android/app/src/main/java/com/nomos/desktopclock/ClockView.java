package com.nomos.desktopclock;

import android.content.Context;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Paint;
import android.graphics.Rect;
import android.graphics.RectF;
import android.view.OrientationEventListener;
import android.view.Surface;
import android.view.View;
import android.view.WindowManager;

import java.time.LocalDate;
import java.time.LocalDateTime;
import java.util.Arrays;

/**
 * 时钟视图：静态底图按天缓存，动态指针层逐帧在物理像素上解析抗锯齿渲染，
 * 对应桌面版 render_face() 的“静态底图 + 动态指针层 + 柔和投影”结构。
 */
public class ClockView extends View {
    /**
     * 动态层局部区域（逻辑像素）：以表盘中心 (CX, CY) 为中心的 BOX 见方窗口。
     * 表盘画布在加入表带后向下扩展为 H=560、CY=280，因此动态层必须以
     * (CX, CY) 为中心重新定位，否则指针会画在窗口边缘之外（指针消失）。
     */
    private static final int BOX = 260;
    private static final int OX0 = (int) ClockRenderer.CX - BOX / 2;   // = 30
    private static final int OY0 = (int) ClockRenderer.CY - BOX / 2;   // = 150

    public interface OnFrameListener {
        void onFrame(LocalDateTime now);
    }

    private final ClockRenderer renderer;
    private final Paint basePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint handsPaint = new Paint(Paint.FILTER_BITMAP_FLAG);
    private final Paint shadowPaint = new Paint(Paint.FILTER_BITMAP_FLAG);
    private final Paint layerPaint = new Paint();
    private final Rect srcRect = new Rect();
    private final RectF dstRect = new RectF();

    private float opacity = 1f;
    private Bitmap base;
    private LocalDate baseDate;
    private boolean renderingBase;
    private int handSize;
    private Bitmap handsBmp;
    private Bitmap shadowBmp;
    private int[] px;
    private int[] shadowPx;
    private int[] tmpA;
    private int[] tmpB;
    private OnFrameListener frameListener;
    private OrientationEventListener orientationListener;
    private int displayRotationDeg = 0;

    /**
     * 读取系统当前显示方向（角度），用于把传感器得到的“设备绝对方向”
     * 换算成“相对于屏幕内容的方向”。
     */
    private int readDisplayRotationDeg() {
        try {
            WindowManager wm = (WindowManager) getContext().getSystemService(Context.WINDOW_SERVICE);
            if (wm == null) {
                return 0;
            }
            switch (wm.getDefaultDisplay().getRotation()) {
                case Surface.ROTATION_90:
                    return 90;
                case Surface.ROTATION_180:
                    return 180;
                case Surface.ROTATION_270:
                    return 270;
                default:
                    return 0;
            }
        } catch (Exception e) {
            return 0;
        }
    }

    /**
     * 手机倒置（相对屏幕内容约 180°）时把表盘旋转 180°，正立时转回。
     * 同时兼容“系统自动旋转开启”（显示已翻转）和“自动旋转关闭”两种情况。
     */
    private void applyDeviceOrientation(int angle) {
        displayRotationDeg = readDisplayRotationDeg();
        int rel = ((angle - displayRotationDeg) % 360 + 360) % 360;
        int target = (rel >= 135 && rel <= 225) ? 180 : 0;
        if (Math.abs(getRotation() - target) > 1f) {
            animate()
                    .rotation(target)
                    .setDuration(250)
                    .start();
        }
    }

    public ClockView(Context context) {
        super(context);
        renderer = new ClockRenderer(context);
        setWillNotDraw(false);
    }

    public void setOpacity(float value) {
        opacity = Math.max(0f, Math.min(1f, value));
        invalidate();
    }

    public float getOpacity() {
        return opacity;
    }

    public void setOnFrameListener(OnFrameListener listener) {
        frameListener = listener;
    }

    private void ensureHandsBuffers(int n) {
        if (handSize == n && handsBmp != null) {
            return;
        }
        handSize = n;
        int total = n * n;
        px = new int[total];
        shadowPx = new int[total];
        tmpA = new int[total];
        tmpB = new int[total];
        if (handsBmp != null) {
            handsBmp.recycle();
            shadowBmp.recycle();
        }
        handsBmp = Bitmap.createBitmap(n, n, Bitmap.Config.ARGB_8888);
        shadowBmp = Bitmap.createBitmap(n, n, Bitmap.Config.ARGB_8888);
    }

    private void renderHands(LocalDateTime now, float s, int n) {
        Arrays.fill(px, 0);
        float cx = (ClockRenderer.CX - OX0) * s;
        float cy = (ClockRenderer.CY - OY0) * s;
        float subCy = (ClockRenderer.CY + 59 - OY0) * s;

        // 连续走时（与真实机械表一致的平滑扫秒）
        double secVal = now.getSecond() + now.getNano() / 1_000_000_000.0;
        double minVal = now.getMinute() + secVal / 60.0;
        double hourVal = (now.getHour() % 12) + minVal / 60.0;
        double aHour = Math.toRadians(hourVal * 30.0 - 90.0);
        double aMin = Math.toRadians(minVal * 6.0 - 90.0);
        double aSec = Math.toRadians(secVal * 6.0 - 90.0);

        // 主指针：时针在下、分针在上
        HandsRenderer.drawHand(px, n, cx, cy, aHour, 78.0f, 3.8f, 10.0f, s, 0.26f, true);
        HandsRenderer.drawHand(px, n, cx, cy, aMin, 116.0f, 2.8f, 10.0f, s, 0.26f, true);

        // 中心银白轴帽（Omega Speedmaster Chronoscope 抛光钢色）+ 银色中心销
        HandsRenderer.drawLitDisc(px, n, cx, cy, 5.6f * s,
                Math.max(1f, 0.6f * s), 0xFF6C6D73, 0.55f);
        HandsRenderer.drawPin(px, n, cx, cy, 2.2f * s, 0.5f * s, 0xFFE8E9EC, 0xFF6076A4);

        // 小秒盘指针（细长直针，末端收尖）
        HandsRenderer.drawHand(px, n, cx, subCy, aSec, 20.5f, 1.5f, 4.0f, s, 0.22f, false);
        HandsRenderer.drawLitDisc(px, n, cx, subCy, 2.2f * s, 0f, 0, 0.45f);
        HandsRenderer.drawPin(px, n, cx, subCy, 0.75f * s, 0f, 0xFFE8E9EC, 0);

        // 表盘上的浅浅投影：光源在上方，阴影向下偏移并轻微模糊
        HandsRenderer.makeShadow(px, shadowPx, tmpA, tmpB, n, s, 0.38f);
        handsBmp.setPixels(px, 0, n, 0, 0, n, n);
        shadowBmp.setPixels(shadowPx, 0, n, 0, 0, n, n);
    }

    @Override
    protected void onDraw(Canvas canvas) {
        int w = getWidth();
        int h = getHeight();
        if (w == 0 || h == 0) {
            return;
        }
        LocalDateTime now = LocalDateTime.now();
        LocalDate today = now.toLocalDate();
        if (base == null) {
            // 首帧没有底图：同步渲染一次（此后换日都走后台线程）
            base = renderer.renderStatic(today);
            baseDate = today;
            srcRect.set(0, 0, base.getWidth(), base.getHeight());
        } else if (!today.equals(baseDate) && !renderingBase) {
            // 跨日：后台线程渲染新底图，期间继续用旧日期的表盘（指针照常走动）
            renderingBase = true;
            LocalDate renderDate = today;
            new Thread(() -> {
                Bitmap fresh = renderer.renderStatic(renderDate);
                LocalDate date = renderDate;
                Bitmap old;
                synchronized (this) {
                    old = base;
                    base = fresh;
                    baseDate = date;
                    srcRect.set(0, 0, fresh.getWidth(), fresh.getHeight());
                    renderingBase = false;
                }
                if (old != null) {
                    old.recycle();
                }
                postInvalidateOnAnimation();
            }, "clock-base-render").start();
        }

        float s = Math.min(w / (float) ClockRenderer.W, h / (float) ClockRenderer.H);
        float offX = (w - ClockRenderer.W * s) / 2f;
        float offY = (h - ClockRenderer.H * s) / 2f;

        int n = Math.max(8, Math.round(BOX * s));
        ensureHandsBuffers(n);
        renderHands(now, s, n);

        // 与桌面版一致：整体透明度作用于“底图+投影+指针”的最终合成结果，
        // 而不是逐层分别乘 alpha（否则指针会比表盘更不透明）。
        // 硬件画布上按表盘范围建一次保存图层（每帧复用其纹理池内存）。
        float dialW = ClockRenderer.W * s;
        float dialH = ClockRenderer.H * s;
        layerPaint.setAlpha(Math.round(opacity * 255f));
        canvas.saveLayer(offX, offY, offX + dialW, offY + dialH, layerPaint);
        canvas.translate(offX, offY);

        dstRect.set(0f, 0f, dialW, dialH);
        canvas.drawBitmap(base, srcRect, dstRect, basePaint);
        canvas.drawBitmap(shadowBmp, OX0 * s, OY0 * s + 2.4f * s, shadowPaint);
        canvas.drawBitmap(handsBmp, OX0 * s, OY0 * s, handsPaint);

        canvas.restore();

        if (frameListener != null) {
            frameListener.onFrame(now);
        }
        if (getWindowVisibility() == VISIBLE) {
            postInvalidateOnAnimation();
        }
    }

    @Override
    protected void onAttachedToWindow() {
        super.onAttachedToWindow();
        if (orientationListener == null) {
            orientationListener = new OrientationEventListener(getContext()) {
                @Override
                public void onOrientationChanged(int angle) {
                    // angle == ORIENTATION_UNKNOWN (-1) 时保持当前状态
                    if (angle >= 0) {
                        applyDeviceOrientation(angle);
                    }
                }
            };
        }
        if (orientationListener.canDetectOrientation()) {
            orientationListener.enable();
        }
    }

    @Override
    protected void onDetachedFromWindow() {
        if (orientationListener != null) {
            orientationListener.disable();
        }
        super.onDetachedFromWindow();
    }

    @Override
    protected void onWindowVisibilityChanged(int visibility) {
        super.onWindowVisibilityChanged(visibility);
        if (visibility == VISIBLE) {
            postInvalidateOnAnimation();
        }
    }
}
