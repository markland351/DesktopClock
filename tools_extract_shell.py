# -*- coding: utf-8 -*-
"""从实物照片 sam.jpg 中提取表壳（金色表圈）与表冠，输出为桌面时钟可直接叠加的
透明 PNG 素材。

做法要点：
  * 表壳环按极坐标展开成「角度 × 半径」长条再重映射回正圆；
  * 内圈（r 344~366）使用照片里的真实金圈纹理，保留实物抛光质感；
  * 外圈（r 366~380）改为合成：取该半径处的角度向明暗剖面做环形中值+高斯
    平滑，得到干净的金色基色，再叠加抛光高光渐变。这样外轮廓是数学上的
    整圆，既不会把摄影棚白底（抛光高光与背景几乎同色）带进来形成白斑毛刺，
    也不会带进 12/6 点钟方向的皮表带褐斑；
  * 表冠裁剪起点放在表壳外缘之内，两者重叠 2px 左右，合成时无缝贴合。

输出目录 assets/：
  case_ring.png  金色表壳环（RGBA，内圈镂空、外缘 1px 羽化）
  crown.png      表冠裁切（RGBA，白背景泛洪抠除、接缝阴影柔化）
  geometry.json  表冠落位与半径换算参数（逻辑像素）
"""

import json
import math
import os

import numpy as np
from PIL import Image, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "sam.jpg")
OUT_DIR = os.path.join(HERE, "assets")

# ---------------------------------------------------------------- 照片几何
PH_CX, PH_CY = 522.0, 749.7
PH_R_DIAL = 343.0        # 白盘面外缘（金圈内缘）
PH_RING_IN = 348.0       # 取图环内边界（避开照片里 r340~346 的黑色分钟刻度轨）
PH_RING_TEXT = 366.0     # 真实纹理带的终点（以此为界分成纹理带/抛光带）
PH_RING_OUT = 380.0      # 表壳外缘

CROWN_X0, CROWN_X1 = 889, 951   # 含表壳最外缘几像素，保证与壳体重叠
CROWN_Y0, CROWN_Y1 = 686, 814

# ---------------------------------------------------------------- 软件几何
DIAL_R = 140.0
CASE_R = 155.5
SS = 4                   # 超采样倍数（与 desktop_clock.py 一致）

K_LOGIC = DIAL_R / PH_R_DIAL      # 照片像素 -> 软件逻辑像素
K = SS * K_LOGIC                  # 照片像素 -> 软件设备像素

NA = 1440                # 展开图角度分辨率
NR = 200                 # 展开图径向分辨率


def photo_r_to_logical(r):
    """照片半径 -> 软件逻辑半径（表壳贴图的径向映射，与几何参数一致）。"""
    return DIAL_R + (r - PH_RING_IN) * (CASE_R - DIAL_R) / (PH_RING_OUT - PH_RING_IN)


def _bilinear(a, xs, ys):
    """在照片上双线性采样。"""
    h, w = a.shape[:2]
    x0 = np.floor(xs).astype(int)
    y0 = np.floor(ys).astype(int)
    fx = (xs - x0)[..., None]
    fy = (ys - y0)[..., None]
    x0 = np.clip(x0, 0, w - 1)
    y0 = np.clip(y0, 0, h - 1)
    x1 = np.clip(x0 + 1, 0, w - 1)
    y1 = np.clip(y0 + 1, 0, h - 1)
    top = a[y0, x0] * (1 - fx) + a[y0, x1] * fx
    bot = a[y1, x0] * (1 - fx) + a[y1, x1] * fx
    return top * (1 - fy) + bot * fy


def _sample_polar(a, ang, rad):
    return _bilinear(a, PH_CX + rad * np.cos(ang), PH_CY + rad * np.sin(ang))


def _unwrap(a):
    """把表壳环展开成 (NR, NA, 3) 的长条，同时返回每行对应的照片半径。"""
    ang = np.linspace(0.0, 2.0 * math.pi, NA, endpoint=False)
    rad = np.linspace(PH_RING_IN, PH_RING_OUT, NR)
    A, R = np.meshgrid(ang, rad)
    return _sample_polar(a, A, R), rad


def _circular_smooth(profile, sigma):
    """对环状序列做高斯平滑（首尾相接）。profile 形状 (N,) 或 (N, C)。"""
    n = profile.shape[0]
    k = int(sigma * 4) + 1
    x = np.arange(-k, k + 1)
    g = np.exp(-0.5 * (x / sigma) ** 2)
    g /= g.sum()
    pad = np.concatenate([profile[-k:], profile, profile[:k]], axis=0)
    flat = pad.reshape(pad.shape[0], -1)
    out = np.empty_like(flat, dtype=np.float64)
    for c in range(flat.shape[1]):
        out[:, c] = np.convolve(flat[:, c], g, mode="same")
    out = out[k:-k]
    return out.reshape(profile.shape)


def _circular_median(profile, width):
    """对环状序列做滑动中值滤波（首尾相接）。profile 形状 (N,) 或 (N, C)。"""
    n = profile.shape[0]
    h = width // 2
    pad = np.concatenate([profile[-h:], profile, profile[:h]], axis=0)
    out = np.empty_like(profile, dtype=np.float64)
    for i in range(n):
        out[i] = np.median(pad[i:i + width], axis=0)
    return out


def _build_polished_profile(strip, rad, j_text):
    """从纹理带末端提取干净的金色角度剖面，作为外圈抛光带的基础色。

    做法：取 r≈PH_RING_TEXT 附近若干行做角度向中值滤波（去毛刺），
    再做环形高斯平滑（去光照抖动），得到每个角度一处稳定金色。
    """
    band = strip[max(j_text - 4, 0):j_text + 5]           # (9, NA, 3)
    prof = np.median(band, axis=0)                        # (NA, 3)
    prof = _circular_median(prof, 25)
    prof = _circular_smooth(prof, 12)
    return prof


def _despeckle(strip, j_text):
    """清除纹理带里的过曝白斑。

    实物表圈顶部的镜面反射在照片里会烧成纯白（255,255,255），这些像素
    叠到桌面上就是一圈"毛刺"。把纯白且与邻域差异大的像素，用同一角度
    稍内侧的正常金色替换，既保留反射的明亮感又不会烧成白。
    """
    out = strip.copy()
    lum = out.mean(axis=2)
    white = (lum > 244) & ((out.max(axis=2) - out.min(axis=2)) < 14)
    for j in range(j_text):
        for c in range(NA):
            if not white[j, c]:
                continue
            # 在同角度更内侧找一段正常像素作为替代
            lo = max(j - 12, 0)
            band = out[lo:j, c]
            band = band[~white[lo:j, c]]
            if len(band) < 3:
                continue
            out[j, c] = np.median(band, axis=0)
    return out


def _brighten_inner(strip, rad, j_text):
    """把金环内缘的凹陷暗影提亮，消除表盘边缘的黑线。

    实物表圈与白色盘面交界处有一圈凹陷暗边（照片半径 348~366，亮度只有
    140 左右，而抛光带在 190 以上），直接贴到软件表盘边缘就形成一圈黑线。
    这里把整段暗边区按半径线性提亮到与抛光带一致的亮度，最内圈提得最多，
    越往外越少，到纹理带末端时完全保持原样。
    """
    out = strip.copy()
    # 暗边区：最内行 -> j_text 行
    n = j_text + 1
    ref_row = max(j_text - max(j_text // 4, 1), 0)
    ref_lum = out[ref_row].mean(axis=1, keepdims=True)
    for j in range(n):
        t = j / float(max(n - 1, 1))              # 0 = 最内圈, 1 = 纹理带末端
        w = (1.0 - t) ** 1.6                       # 越靠内提得越多
        cur = out[j]
        cur_lum = cur.mean(axis=1, keepdims=True)
        # 提到基准亮度，但不超过 1.9 倍，避免把亮部烧掉
        scale = np.clip(ref_lum / np.maximum(cur_lum, 1.0), 1.0, 1.9)
        out[j] = cur * (1 - w) + cur * scale * w
    return out


def _repair_inner(strip, j_text):
    """修复纹理带内侧被皮表带/暗阴影污染的像素（沿角度方向环状插值）。"""
    lum = strip.mean(axis=2)
    valid = lum > 105.0
    out = strip.copy()
    for j in range(j_text + 1):
        if valid[j].all():
            continue
        idx = np.nonzero(valid[j])[0]
        if len(idx) == 0:
            out[j] = strip[min(j + 1, j_text)]
            continue
        known_x = np.concatenate([idx, idx + NA])
        known_v = np.concatenate([out[j][idx], out[j][idx]])
        for c in range(NA):
            if valid[j][c]:
                continue
            k = int(np.searchsorted(known_x, c))
            k = min(max(k, 1), len(known_x) - 1)
            x0, x1 = known_x[k - 1], known_x[k]
            v0, v1 = known_v[k - 1], known_v[k]
            out[j, c] = v0 if x1 == x0 else v0 + (v1 - v0) * (c - x0) / float(x1 - x0)
    return out


def _polish_band(strip, rad, j_text, profile):
    """把纹理带之外的部分替换成抛光金，并做平滑过渡。

    抛光带颜色 = 干净金色基色 × 抛光渐变；最外沿叠加镜面高光。
    高光强度做了封顶，避免出现过曝白斑（那正是上一版"毛刺"的来源）。
    """
    out = strip.copy()
    nr = out.shape[0]
    n_out = nr - j_text
    for j in range(j_text, nr):
        t = (j - j_text) / float(max(n_out - 1, 1))      # 0 = 纹理带末端, 1 = 最外
        # 抛光渐变：越外越亮，最外沿一道镜面高光（强度封顶，不产生白斑）
        lift = 1.0 + 0.14 * t + 0.08 * t * t
        polished = profile * lift
        if t > 0.45:
            g = polished.mean(axis=1, keepdims=True)
            polished = polished * 0.76 + g * 0.24
            # 高光只轻微提亮，且压上限，避免整圈过曝成白
            polished = polished + (t - 0.45) * 22.0
            np.clip(polished, 0, 236, out=polished)
        # 过渡：纹理带末端先保留少量真实纹理，再完全交给抛光带
        w = min(max((t - 0.05) / 0.35, 0.0), 1.0)
        w = w * w * (3 - 2 * w)                             # smoothstep
        out[j] = out[j] * (1 - w) + polished * w
    return out


def _rewrap(strip, size):
    """把处理后的长条重映射回正圆（软件画布的设备像素坐标）。"""
    na, nr = strip.shape[1], strip.shape[0]
    c = size / 2.0
    r_in = DIAL_R * SS
    r_out = CASE_R * SS
    yy, xx = np.mgrid[0:size, 0:size]
    dx = xx - c + 0.5
    dy = yy - c + 0.5
    r = np.sqrt(dx * dx + dy * dy)
    ang = np.arctan2(dy, dx)

    u = (r - r_in) / (r_out - r_in)
    col = (ang % (2.0 * math.pi)) / (2.0 * math.pi) * na
    row = np.clip(u, 0.0, 1.0) * (nr - 1)

    c0 = np.floor(col).astype(int) % na
    c1 = (c0 + 1) % na
    rf = np.floor(row)
    r0 = np.clip(rf.astype(int), 0, nr - 1)
    r1 = np.clip(r0 + 1, 0, nr - 1)
    fc = (col - np.floor(col))[..., None]
    fr = (row - rf)[..., None]

    top = strip[r0, c0] * (1 - fc) + strip[r0, c1] * fc
    bot = strip[r1, c0] * (1 - fc) + strip[r1, c1] * fc
    rgb = top * (1 - fr) + bot * fr

    # alpha：内圈实心贴住表盘，外缘 1 设备像素羽化到透明
    aa = 1.0
    alpha = np.clip((r - (r_in - aa)) / aa, 0.0, 1.0)
    alpha *= np.clip((r_out + aa) - r, 0.0, 1.0)

    out = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8),
                     (alpha * 255).astype(np.uint8)])
    return Image.fromarray(out, "RGBA")


def build_case_ring(a):
    strip, rad = _unwrap(a)
    j_text = int(np.argmin(np.abs(rad - PH_RING_TEXT)))
    profile = _build_polished_profile(strip, rad, j_text)
    strip = _repair_inner(strip, j_text)
    strip = _despeckle(strip, j_text)
    strip = _brighten_inner(strip, rad, j_text)
    strip = _polish_band(strip, rad, j_text, profile)
    size = int(round(2 * CASE_R * SS))
    return _rewrap(strip, size), size


# ---------------------------------------------------------------- 表冠
def _background_mask(rgb, tol=16):
    """返回 1=前景 / 0=连通到画幅边缘的近白背景。"""
    h, w = rgb.shape[:2]
    near_white = (rgb.min(axis=2) > 236) & ((rgb.max(axis=2) - rgb.min(axis=2)) < tol)
    seed = np.zeros((h, w), bool)
    seed[0, :] = near_white[0, :]
    seed[-1, :] = near_white[-1, :]
    seed[:, 0] = near_white[:, 0]
    seed[:, -1] = near_white[:, -1]
    reach = seed.copy()
    for _ in range(max(h, w)):
        nxt = reach.copy()
        nxt[1:, :] |= reach[:-1, :]
        nxt[:-1, :] |= reach[1:, :]
        nxt[:, 1:] |= reach[:, :-1]
        nxt[:, :-1] |= reach[:, 1:]
        nxt &= near_white
        if nxt.sum() == reach.sum():
            break
        reach = nxt
    return (~reach).astype(np.float64)


def build_crown(a):
    """裁出表冠，抠掉白背景，柔化与表壳之间的暗接缝。

    返回 (贴图, 冠体左缘列)。冠体左缘指真正的金属圆柱起始处；
    裁剪区左侧那一段表壳只是用来做无缝衔接的过渡，不能算进冠体宽度。
    """
    crop = a[CROWN_Y0:CROWN_Y1, CROWN_X0:CROWN_X1]
    fg = _background_mask(crop)

    mask = Image.fromarray((fg * 255).astype(np.uint8), "L")
    core = mask.filter(ImageFilter.MinFilter(3))
    alpha_img = core.filter(ImageFilter.GaussianBlur(0.6))
    alpha = np.asarray(alpha_img).astype(np.float64) / 255.0

    # 冠体左缘：取中间高度那行的实体起始位置（此时表壳侧尚未并入）
    mid = crop.shape[0] // 2
    mid_solid = np.nonzero(alpha[mid] > 0.3)[0]
    body_left = int(mid_solid[0]) if len(mid_solid) else 0

    # 去白边：照片上像素 = alpha*前景色 + (1-alpha)*白底，解出纯前景色
    strong = (alpha > 0.3)[..., None]
    safe = np.maximum(alpha, 1e-3)[..., None]
    fg_rgb = np.clip((crop - 255.0 * (1.0 - safe)) / safe, 0, 255)
    fg_rgb = np.where(strong, fg_rgb, crop)

    # 水平闭运算：照片里表冠与表壳的弯曲边缘之间有一道白色缝隙，
    # 表冠上下两端收窄处也有空隙。这些空隙合成后就是桌面透出来的"缝"。
    # 逐行把最左实体像素到最右实体像素之间全部填实（按两侧金色插值），
    # 冠体轮廓仍然保持上下的圆角收口，但内部和左侧不再有洞。
    for r in range(crop.shape[0]):
        solid = np.nonzero(alpha[r] > 0.3)[0]
        if len(solid) < 2:
            continue
        L, R = solid[0], solid[-1]
        if R <= L:
            continue
        left_col = fg_rgb[r, L]
        right_col = fg_rgb[r, R]
        span = R - L
        for c in range(L, R + 1):
            if alpha[r, c] > 0.3:
                continue
            t = (c - L) / float(span)
            fg_rgb[r, c] = left_col * (1 - t) + right_col * t
            alpha[r, c] = 1.0
        # 左端再向左延伸到裁剪边界，确保压进表壳
        if L > 0:
            fg_rgb[r, :L] = left_col
            alpha[r, :L] = 1.0

    # 柔化左端与表壳之间的暗缝：接缝在照片里是表壳投在冠根上的阴影，
    # 直接保留会在合成后形成一道割裂的暗线/纯黑块。这里把左端几列的
    # 暗像素用同列稍右侧的金属色替换，压掉硬边但保留立体感。
    seam_cols = 6
    lum = fg_rgb.mean(axis=2)
    for c in range(seam_cols):
        col_mask = alpha[:, c] > 0.3
        if col_mask.sum() < 5:
            continue
        ref = fg_rgb[:, c + seam_cols:][alpha[:, c + seam_cols:] > 0.3]
        if len(ref) == 0:
            continue
        mean_ref = ref.mean(axis=0)
        dark = (lum[:, c] < 100) & col_mask
        fg_rgb[dark, c] = fg_rgb[dark, c] * 0.35 + mean_ref * 0.65

    # 冠根阴影整体提亮：照片里冠根有一片接近纯黑的投影，叠到金色表壳上
    # 会显得是个黑洞。把整块过暗的阴影抬到与周围金属协调的亮度，
    # 只保留轻微的暗部层次。
    lum = fg_rgb.mean(axis=2)
    too_dark = (lum < 70) & (alpha > 0.3)
    if too_dark.any():
        ref_mask = alpha > 0.3
        mean_gold = fg_rgb[ref_mask].mean(axis=0)
        floor = mean_gold * 0.42
        fg_rgb[too_dark] = np.maximum(fg_rgb[too_dark], floor)

    # 轻度降噪，再做滚花增强（实物圆柱侧壁的齿纹是横向明暗条纹）
    lum = fg_rgb.mean(axis=2)
    lum = np.asarray(
        Image.fromarray(lum.astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(1.2)),
        dtype=np.float64,
    )
    blur = np.asarray(
        Image.fromarray(lum.astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(3.0)),
        dtype=np.float64,
    )
    detail = np.clip((lum - blur) * 1.8, -45, 45)
    lum2 = np.clip(lum + detail, 0, 255)
    ratio = lum2 / np.maximum(lum, 1.0)
    fg_rgb = np.clip(fg_rgb * ratio[..., None], 0, 255)

    # 圆柱塑形：靠近表壳一侧处于阴影里，越往外越亮
    w = crop.shape[1]
    x_norm = np.linspace(0.0, 1.0, w)[None, :, None]
    shade = 0.88 + 0.28 * np.sin(np.clip(x_norm, 0, 1) * math.pi * 0.85) ** 1.4
    fg_rgb = np.clip(fg_rgb * shade, 0, 255)

    crown = np.dstack([
        fg_rgb.astype(np.uint8),
        (np.clip(alpha, 0, 1) * 255).astype(np.uint8),
    ])
    img = Image.fromarray(crown, "RGBA")
    tw = max(1, int(round(img.size[0] * K)))
    th = max(1, int(round(img.size[1] * K)))
    return img.resize((tw, th), Image.LANCZOS), body_left


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    a = np.asarray(Image.open(SRC).convert("RGB")).astype(np.float64)

    ring, size = build_case_ring(a)
    ring.save(os.path.join(OUT_DIR, "case_ring.png"))

    crown, body_left = build_crown(a)
    crown.save(os.path.join(OUT_DIR, "crown.png"))

    # 表冠落位：冠体在照片里是从表壳右侧凸出的圆柱，冠体左缘紧贴壳缘。
    # 裁剪区左边带了一段表壳（用于无缝衔接），落位要按「冠体实际左缘」对齐，
    # 不能按裁剪区左边界对齐，否则冠体会被整体右移、留出缝隙。
    body_left_photo_x = CROWN_X0 + body_left / K
    crown_left = photo_r_to_logical(body_left_photo_x - PH_CX)
    crown_w = (CROWN_X1 - body_left_photo_x) * K_LOGIC

    geo = {
        "dial_r": DIAL_R,
        "case_r": CASE_R,
        "ss": SS,
        "crown_left_logical": crown_left,
        "crown_top_logical": -(CROWN_Y1 - CROWN_Y0) / 2.0 * K_LOGIC,
        "crown_w_logical": crown_w,
        "crown_h_logical": (CROWN_Y1 - CROWN_Y0) * K_LOGIC,
        "crown_w": crown.size[0],
        "crown_h": crown.size[1],
        "ring_size": size,
    }
    with open(os.path.join(OUT_DIR, "geometry.json"), "w", encoding="utf-8") as f:
        json.dump(geo, f, indent=2)

    print("case_ring.png:", size, "x", size)
    print("crown.png:", crown.size, "冠体左缘列:", body_left)
    print("geometry:", geo)


if __name__ == "__main__":
    main()
