"""渲染引擎：照片 -> 带光影边框的成品图。

渲染管线：
1. 打开图片（HEIC 兼容 + EXIF 方向转正）
2. 读取 EXIF，与用户手动修改合并
3. 按预设计算画布与照片位置
4. 画背景（纯色 / 主色渐变 / 毛玻璃模糊延伸）
5. 画照片（圆角 + 投影）—— 投影机制借鉴 stellar-neo
6. 画底部文字区（参数条 / 拍立得 / 电影 / 极简）
7. 返回 RGB 成品（预览与导出同一条管线，只差分辨率）

版式思路借鉴 ppl42/exif-frame（参数条 + 竖线分隔 + 机型/镜头分行）。
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from . import exif_reader, filters, palette, presets, raw_reader, resources, transform
from .exif_reader import read_exif

EMPTY_EXIF = {k: "" for k in exif_reader.FIELDS}


# ---------------------------------------------------------------- 配置

@dataclass
class FrameConfig:
    style: str = presets.DEFAULT_STYLE
    pad_scale: float = 1.0            # 留白整体缩放 0.6 ~ 1.6
    photo_shadow: bool = True         # 照片投影开关
    title: str = ""                   # 主标题
    subtitle: str = ""                # 副标题
    signature: str = ""               # 署名
    show_model: bool = True
    show_lens: bool = True
    show_focal: bool = True
    show_aperture: bool = True
    show_shutter: bool = True
    show_iso: bool = True
    show_date: bool = True
    separator: str = "  "
    logo_mode: str = "auto"           # auto | none | custom
    logo_path: str = ""               # 自定义 logo 图片
    logo_tint: str = "auto"           # auto | black | white | original
    manual_exif: dict = field(default_factory=dict)  # 用户手改的 EXIF 覆盖
    bg_dim: float = 0.0               # 背景压暗 0~0.5（毛玻璃/渐变提高文字对比度）
    transform: Optional[transform.Transform] = None  # 旋转 / 裁切（每张照片独立）
    filter_key: str = "none"          # 滤镜（见 filters.PRESETS）
    filter_strength: float = 1.0      # 滤镜强度 0~1
    logo_replaces_model: bool = True  # 有 logo 时是否隐去机型文字（两者信息重复）
    logo_position: str = "right"      # right=参数条最右；replace_model=占据机型文字位置
    ratio_scope: str = "frame"        # frame=裁切比例按「整个成品」算；photo=只按中间照片算
    text_color_mode: str = "auto"     # auto=按背景亮度自动；dark=强制黑字；light=强制白字


# ---------------------------------------------------------------- 基础工具

def open_image(path: str, max_edge: int = 0) -> Image.Image:
    """打开图片 -> RGBA，按 EXIF 方向转正。

    普通格式走 Pillow；RAW（NEF/CR2/ARW/DNG…）走 raw_reader 提取内嵌 JPEG，
    因为 Pillow 解不了 RAW 像素。max_edge > 0 时允许 RAW 走降分辨率解码，
    结果不小于该尺寸（调用方随后会缩放到精确值）。
    """
    if raw_reader.is_raw(path):
        return raw_reader.open_raw(path, max_edge=max_edge)
    img = Image.open(path)
    img = ImageOps.exif_transpose(img)
    if img.mode != "RGBA":
        img = img.convert("RGBA")
    return img


_font_cache: dict = {}


def _load_font(bold: bool, size: int) -> ImageFont.FreeTypeFont:
    key = (bold, size)
    if key in _font_cache:
        return _font_cache[key]
    font = None
    paths = [resources.FONT_BOLD if bold else resources.FONT_REGULAR,
             resources.FONT_REGULAR if bold else resources.FONT_BOLD]
    paths += [p for p in resources.SYSTEM_FONT_CANDIDATES]
    for p in paths:
        try:
            if p and Path(p).exists():
                font = ImageFont.truetype(p, size)
                break
        except Exception:
            continue
    if font is None:
        font = ImageFont.load_default(size)
    _font_cache[key] = font
    return font


def _text_w(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    return draw.textlength(text, font=font)


def _fit_font(draw, text: str, max_w: float, base_size: int, bold: bool):
    """文字超宽时逐级缩字号；仍超宽则省略号截断。返回 (font, text)。"""
    if not text:
        return _load_font(bold, base_size), text
    size = base_size
    font = _load_font(bold, size)
    while size > max(10, int(base_size * 0.55)):
        if _text_w(draw, text, font) <= max_w:
            return font, text
        size = int(size * 0.92)
        font = _load_font(bold, size)
    if _text_w(draw, text, font) <= max_w:
        return font, text
    # 截断加省略号
    shown = text
    while shown and _text_w(draw, shown + "…", font) > max_w:
        shown = shown[:-1]
    return font, (shown + "…" if shown else "")


def _draw_text(draw, xy, text: str, font, fill):
    """画一行字（纯色，不加描边 / 阴影 / 光晕）。"""
    draw.text(xy, text, font=font,
              fill=tuple(fill) + (255,) if len(fill) == 3 else fill)


def _tint_logo(logo: Image.Image, tint: str) -> Image.Image:
    """把 logo 染成纯黑/纯白（保留 alpha）。"""
    if tint not in ("black", "white"):
        return logo
    logo = logo.convert("RGBA")
    alpha = logo.getchannel("A")
    solid = Image.new("RGBA", logo.size, (20, 20, 22, 255) if tint == "black" else (250, 250, 252, 255))
    solid.putalpha(alpha)
    return solid


def _text_logo_image(brand: str, target_h: int, color) -> Optional[Image.Image]:
    """没有图片 logo 时，用加粗品牌名生成文字 logo（RGBA，垂直居中防裁切）。"""
    if not brand or target_h <= 0:
        return None
    font = _load_font(True, int(target_h * 0.82))
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    w = int(probe.textlength(brand, font=font))
    img = Image.new("RGBA", (max(1, w), target_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    bbox = draw.textbbox((0, 0), brand, font=font)
    text_h = bbox[3] - bbox[1]
    y = (target_h - text_h) // 2 - bbox[1]
    draw.text((0, y), brand, font=font, fill=tuple(color) + (255,))
    return img


# ---------------------------------------------------------------- 主渲染

def _merge_exif(exif: dict, manual: dict) -> dict:
    out = dict(exif or EMPTY_EXIF)
    for key, value in (manual or {}).items():
        if key in out and value:
            out[key] = str(value)
    return out


def _background(img: Image.Image, size: tuple, mode: str, solid_color, dim: float) -> Image.Image:
    width, height = size
    if mode == "solid":
        return Image.new("RGBA", size, tuple(solid_color) + (255,))
    if mode == "gradient":
        colors = palette.dominant_colors(img, n=5)
        grad = palette.gradient_image(size, colors, vertical=height >= width)
        return grad.convert("RGBA")
    if mode == "blur":
        pw, ph = img.size
        scale = max(width / pw, height / ph)
        resized = img.resize((max(1, int(pw * scale)), max(1, int(ph * scale))), Image.LANCZOS)
        left = (resized.width - width) // 2
        top = (resized.height - height) // 2
        cropped = resized.crop((left, top, left + width, top + height))
        blurred = cropped.filter(ImageFilter.GaussianBlur(radius=max(6, min(width, height) * 0.028)))
        if dim > 0:
            blurred = ImageEnhance.Brightness(blurred).enhance(1.0 - dim)
        return blurred.convert("RGBA")
    return Image.new("RGBA", size, (255, 255, 255, 255))


def _sample_bg_luminance(bg: Image.Image, box: tuple) -> float:
    """取「文字实际所在区域」的纯背景平均感知亮度（0-255）。

    必须在贴照片 / 投影之前从背景图上采样：照片投影会伸进参数条上沿，
    把亮度拉低，曾导致浅色毛玻璃被误判成深底。缩到 48×12 再平均，
    既抹掉模糊噪点，又保留渐变里明暗的整体倾向。
    """
    x0, y0, x1, y1 = box
    x0, y0 = max(0, int(x0)), max(0, int(y0))
    x1, y1 = min(bg.width, int(x1)), min(bg.height, int(y1))
    if x1 <= x0 or y1 <= y0:
        region = bg.convert("RGB")
    else:
        region = bg.crop((x0, y0, x1, y1)).convert("RGB")
    small = region.resize((48, 12), Image.BILINEAR)
    pixels = list(small.getdata())
    return sum(palette.luminance(p) for p in pixels) / max(1, len(pixels))


def _resolve_text_scheme(cfg: FrameConfig, bg_lum: float) -> dict:
    """决定文字主色；auto 看背景亮度，dark/light 是手动覆盖。"""
    mode = getattr(cfg, "text_color_mode", "auto")
    if mode == "dark":
        lum = 255.0           # 强制黑字
    elif mode == "light":
        lum = 0.0             # 强制白字
    else:
        lum = bg_lum
    scheme = palette.text_scheme(lum)
    scheme["bg_luminance"] = bg_lum
    scheme["mode"] = mode
    return scheme


def _paste_photo_with_shadow(canvas: Image.Image, photo: Image.Image, pos: tuple,
                             radius: int, shadow: bool, scale: float):
    """照片圆角 + 柔和投影后贴到画布。投影参数随图片尺寸等比缩放。"""
    px, py = pos
    pw, ph = photo.size
    if radius > 0:
        mask = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(mask).rounded_rectangle([(0, 0), (pw - 1, ph - 1)], radius=radius, fill=255)
    else:
        mask = Image.new("L", (pw, ph), 255)

    if shadow:
        blur_r = max(8, int(30 * scale))
        offset = max(2, int(8 * scale))
        pad = int(blur_r * 1.6)
        shadow_canvas = Image.new("RGBA", (pw + pad * 2, ph + pad * 2), (0, 0, 0, 0))
        ImageDraw.Draw(shadow_canvas).rounded_rectangle(
            [(pad, pad), (pad + pw, pad + ph)], radius=radius, fill=(0, 0, 0, 52))
        blurred = shadow_canvas.filter(ImageFilter.GaussianBlur(radius=blur_r))
        canvas.paste(blurred, (px + offset - pad, py + offset - pad), blurred)

    canvas.paste(photo, (px, py), mask)


def _logo_names(exif: dict) -> list:
    """logo 候选名，机型优先于品牌：先试 "Nikon Z6III"，再退到 "Nikon"。"""
    make = exif.get("make", "")
    model = exif.get("model", "")
    brand = exif_reader.brand_of(make, model)
    names = []
    short = exif_reader.model_short_name(make, model)
    if brand and short:
        names.append("{} {}".format(brand, short))
    if brand:
        names.append(brand)
    return names


def _logo_file_candidates(name: str, tint: str) -> list:
    """按 tint 给出候选文件名：专用变体优先，再退回主文件。

    素材命名约定：
        `<名字>.png`         主版本（黑），也是变体缺失时的兜底
        `<名字> white.png`   白色版（深底用）
        `<名字> black.png`   黑色版（可选，一般用主文件即可）
        `<名字> color.png`   原色版（品牌主色）
    自制的机型标可以只放主文件（例如 Nikon Z6III 的黑字版 + 白字版）。
    """
    variant = {"white": " white", "black": " black", "original": " color"}.get(tint)
    if variant:
        return ["{}{}.png".format(name, variant), "{}.png".format(name)]
    return ["{}.png".format(name)]


_LOGO_VARIANT_SUFFIXES = (" white", " black", " color")


def available_logo_names() -> list:
    """素材库里可选的 Logo 名（去掉配色变体后缀、去重排序），供界面下拉使用。"""
    try:
        files = [p.name for p in Path(resources.LOGOS_DIR).iterdir()
                 if p.is_file() and p.suffix.lower() == ".png"]
    except OSError:
        return []
    names = set()
    for filename in files:
        stem = filename[:-4]
        for suffix in _LOGO_VARIANT_SUFFIXES:
            if stem.endswith(suffix):
                stem = stem[: -len(suffix)]
                break
        names.add(stem)
    return sorted(names)


def _load_logo_image(names: list, tint: str, target_h: int) -> Optional[Image.Image]:
    """找 logo 并返回可直接贴图的 RGBA 图（找不到返回 None）。

    规则：
    - 有 `<名字> white.png` / `<名字> black.png` 专用变体时优先用变体，且**不再染色** ——
      变体本身已是针对该底色设计好的配色，染色会丢掉细节（例如白字版里的黄色竖条）。
    - 退回主文件时，单色 logo 随底色染黑/染白；多色的（自制机型标那种带红点的）保留原色。
    """
    if target_h <= 0:
        return None

    def open_scaled(filename):
        path = Path(resources.LOGOS_DIR) / filename
        if not path.exists():
            return None
        try:
            img = Image.open(path).convert("RGBA")
        except Exception:
            return None
        if img.height > 0:
            new_w = max(1, int(img.width * target_h / img.height))
            img = img.resize((new_w, target_h), Image.LANCZOS)
        return img

    # 1) 专用变体（白 / 黑 / 原色）—— 有现成文件就直接用，比运行时染色更准
    if tint in ("white", "black", "original"):
        for name in names:
            variant = open_scaled(_logo_file_candidates(name, tint)[0])
            if variant is not None:
                return variant

    # 2) 主文件
    for name in names:
        logo = open_scaled("{}.png".format(name))
        if logo is None:
            continue
        if tint == "original" or not _is_monochrome(logo):
            return logo
        return _tint_logo(logo, tint)
    return None


def _is_monochrome(logo: Image.Image, tol: int = 30) -> bool:
    """粗略判断 logo 是否单色（抗锯齿会产生大量接近色，所以给容差）。

    单色 logo 可以随底色染黑/染白；多色的（比如自制机型标里的红点）要保留原色。
    """
    try:
        px = logo.convert("RGBA").resize((48, 48))
    except Exception:
        return True
    samples = [p[:3] for p in px.getdata() if p[3] > 128]
    if not samples:
        return True
    base = samples[0]
    return all(max(abs(c[i] - base[i]) for i in range(3)) <= tol for c in samples)


def _resolve_logo_tint(mode: str, text_color) -> str:
    """auto：跟随文字颜色 —— 浅色文字（深底）配白 logo，深色文字配黑 logo。"""
    if mode in ("black", "white", "original"):
        return mode
    return "white" if palette.luminance(text_color) > 140 else "black"


def _params_line(exif: dict, cfg: FrameConfig) -> str:
    parts = []
    if cfg.show_focal and exif.get("focal"):
        parts.append("{}mm".format(exif["focal"]))
    if cfg.show_aperture and exif.get("aperture"):
        parts.append("f/{}".format(exif["aperture"]))
    if cfg.show_shutter and exif.get("shutter"):
        parts.append("{}s".format(exif["shutter"]))
    if cfg.show_iso and exif.get("iso"):
        parts.append("ISO {}".format(exif["iso"]))
    return cfg.separator.join(parts)


def _draw_band(canvas, box, exif, cfg, base_size, text_color, muted_color,
               logo_img):
    """底部参数条版式：左 = 标题/署名块；右 = 机型|镜头 + 参数行；logo 最右。"""
    draw = ImageDraw.Draw(canvas)
    x0, y0, x1, y1 = box
    band_w, band_h = x1 - x0, y1 - y0
    mid_y = (y0 + y1) // 2

    # ---- 右组：机型 | 镜头（第一行）+ 参数行/日期（第二行） ----
    model = exif.get("model", "")
    lens = exif.get("lens", "")
    # 两种放法：
    #   right（默认）      logo 在参数条最右，机型文字照常显示
    #   replace_model      logo 直接占据机型文字的位置，机型名不再单独写一遍
    inline_logo = (getattr(cfg, "logo_position", "right") == "replace_model"
                   and logo_img is not None)
    model_replaced = inline_logo or (cfg.logo_replaces_model and logo_img is not None)
    show_model = cfg.show_model and model and not model_replaced
    show_lens = cfg.show_lens and lens
    params = _params_line(exif, cfg)
    date = exif.get("datetime", "") if cfg.show_date else ""

    line1 = (model if show_model else "", lens if show_lens else "")
    line2 = params
    if date:
        line2 = (params + "   " + date) if params else date

    f_model = _load_font(True, base_size)
    f_lens = _load_font(False, int(base_size * 0.78))
    f_line2 = _load_font(False, int(base_size * 0.80))

    # 右组总宽（含竖线）
    divider_w = max(3, base_size // 12)
    w_model = _text_w(draw, line1[0], f_model) if line1[0] else 0
    w_lens = _text_w(draw, line1[1], f_lens) if line1[1] else 0
    w_line2 = _text_w(draw, line2, f_line2) if line2 else 0
    has_divider = bool(line1[0] and line1[1])
    inline_gap = int(base_size * 0.45)
    logo_gap = int(base_size * 0.9)

    if inline_logo:
        line1_w = logo_img.width + inline_gap + w_lens
    else:
        line1_w = w_model + (divider_w + int(base_size * 0.5) if has_divider else 0) + w_lens
    right_w = max(line1_w, w_line2)

    # 右侧要预留的 logo 宽度（inline 模式不占右侧）
    logo_w = 0 if (inline_logo or logo_img is None) else logo_img.width + logo_gap

    # 空间自适应：右组文字 + logo 超过画布七成时，整体缩小字号 ——
    # 否则右组会一路向左压到标题上（机型 logo 比品牌 logo 宽，容易触发）
    budget = max(140, int(band_w * 0.70))
    if right_w + logo_w > budget:
        shrink = budget / float(right_w + logo_w)
        base_size = max(9, int(base_size * shrink))
        f_model = _load_font(True, base_size)
        f_lens = _load_font(False, int(base_size * 0.78))
        f_line2 = _load_font(False, int(base_size * 0.80))
        divider_w = max(3, base_size // 12)
        w_model = _text_w(draw, line1[0], f_model) if line1[0] else 0
        w_lens = _text_w(draw, line1[1], f_lens) if line1[1] else 0
        w_line2 = _text_w(draw, line2, f_line2) if line2 else 0
        inline_gap = int(base_size * 0.45)
        logo_gap = int(base_size * 0.9)
        if inline_logo:
            line1_w = logo_img.width + inline_gap + w_lens
        else:
            line1_w = w_model + (divider_w + int(base_size * 0.5) if has_divider else 0) + w_lens
        right_w = max(line1_w, w_line2)
        logo_w = 0 if (inline_logo or logo_img is None) else logo_img.width + logo_gap

    # ---- 左组：标题 / 副标题 / 署名 ----
    left_texts = []
    if cfg.title:
        left_texts.append((cfg.title, True, base_size, 1.22))
    if cfg.subtitle:
        left_texts.append((cfg.subtitle, False, int(base_size * 0.76), 1.2))
    if cfg.signature:
        left_texts.append((cfg.signature, False, int(base_size * 0.72), 1.2))

    # 左组可用宽度（给右组和 logo 留位）
    right_reserved = right_w + logo_w + (int(base_size * 1.2) if right_w else 0)
    left_max = max(60, band_w - right_reserved - int(base_size * 0.4))
    fitted = []
    for text, bold, size, lh in left_texts:
        font, shown = _fit_font(draw, text, left_max, size, bold)
        # 加粗行用主色，常规行（副标题/署名）用弱化色，拉开层次
        color = text_color if bold else muted_color
        fitted.append((shown, font, lh, color))

    # 右组两行总高
    has_line1 = bool(line1[0] or line1[1])
    right_block_h = ((int(f_model.size * 1.25) if has_line1 else 0)
                     + (int(f_line2.size * 1.25) if line2 else 0))

    # ---- 垂直排布 ----
    def draw_block(texts, x_left=x0):
        total = sum(int(f.size * lh) for _, f, lh, _c in texts)
        y = mid_y - total // 2
        for shown, font, lh, color in texts:
            _draw_text(draw, (x_left, y), shown, font, color)
            y += int(font.size * lh)
        return total

    # 左组
    draw_block(fitted, x_left=x0)

    # ---- 右组绘制 ----
    y_right = mid_y - right_block_h // 2
    x_right_end = x1 - logo_w
    xx = x_right_end - right_w
    if inline_logo:
        # logo 占据机型文字的位置，镜头名紧随其后
        canvas.paste(logo_img, (int(xx), int(y_right + (f_model.size - logo_img.height) // 2)),
                     logo_img)
        if line1[1]:
            _draw_text(draw, (xx + logo_img.width + inline_gap,
                              y_right + int((f_model.size - f_lens.size) * 0.6)),
                       line1[1], f_lens, muted_color)
    elif line1[0]:
        _draw_text(draw, (xx, y_right), line1[0], f_model, text_color)
        cursor = xx + w_model
        if has_divider:
            # 竖线前后各留半字左右的空隙，否则 "Z6_3|50" 会粘成一团
            div_x = cursor + int(base_size * 0.50)
            draw.line([(div_x, y_right + int(base_size * 0.12)),
                       (div_x, y_right + int(f_model.size * 1.05))],
                      fill=muted_color, width=divider_w)
            cursor = div_x + int(base_size * 0.44)
        if line1[1]:
            _draw_text(draw, (cursor, y_right + int((f_model.size - f_lens.size) * 0.6)),
                       line1[1], f_lens, muted_color)
    elif line1[1]:
        # 机型被 Logo 替代时，镜头名不能跟着消失 —— 它占机型原来的位置
        _draw_text(draw, (xx, y_right), line1[1], f_model, text_color)
    if line2:
        _draw_text(draw, (xx, y_right + int(f_model.size * 1.25)), line2, f_line2,
                   muted_color)

    # ---- logo（右侧模式）----
    if logo_img is not None and not inline_logo:
        # logo 右对齐到 x1：这样它左边缘离文字正好是 logo_gap。
        # （曾经画在 x1 - logo_w，等于把预留的间隙也算进 logo 宽度，导致文字紧贴 logo）
        canvas.paste(logo_img, (x1 - logo_img.width, mid_y - logo_img.height // 2), logo_img)


def _draw_polaroid(canvas, box, exif, cfg, base_size, text_color, muted_color):
    """拍立得：底部居中标题 + 副标题 + 日期。"""
    draw = ImageDraw.Draw(canvas)
    x0, y0, x1, y1 = box
    mid_y = (y0 + y1) // 2
    entries = []
    if cfg.title:
        entries.append((cfg.title, True, base_size))
    if cfg.subtitle:
        entries.append((cfg.subtitle, False, int(base_size * 0.78)))
    date = exif.get("datetime", "") if cfg.show_date else ""
    if date and not cfg.title and not cfg.subtitle:
        entries.append((date, False, int(base_size * 0.78)))
    elif date:
        entries.append((date, False, int(base_size * 0.72)))
    if not entries:
        return
    fonts = [_load_font(bold, size) for _, bold, size in entries]
    total = int(sum(f.size * 1.3 for f in fonts))
    y = mid_y - total // 2
    cx = (x0 + x1) // 2
    for (text, bold, _), font in zip(entries, fonts):
        shown_font, shown = _fit_font(draw, text, x1 - x0 - base_size, font.size, bold)
        w = _text_w(draw, shown, shown_font)
        color = text_color if bold else muted_color
        _draw_text(draw, (cx - w / 2, y), shown, shown_font, color)
        y += int(shown_font.size * 1.3)


def _draw_cinema(canvas, box, exif, cfg, base_size, text_color, muted_color, logo_img):
    """电影宽幕：下边条内左对齐，参数行 + 机型/日期；logo 居右。"""
    draw = ImageDraw.Draw(canvas)
    x0, y0, x1, y1 = box
    mid_y = (y0 + y1) // 2
    params = _params_line(exif, cfg)
    date = exif.get("datetime", "") if cfg.show_date else ""
    model = exif.get("model", "") if (cfg.show_model
                                      and not (cfg.logo_replaces_model and logo_img is not None)) else ""
    line1 = "   ".join(p for p in (params, date) if p)
    line2 = model
    if not line1 and not line2 and logo_img is None:
        return
    logo_w = logo_img.width + int(base_size * 0.9) if logo_img is not None else 0
    f1 = _load_font(False, int(base_size * 0.82))
    f2 = _load_font(True, int(base_size * 0.9))
    y = mid_y - int((f1.size + f2.size) * 0.75)
    if line1:
        _, shown = _fit_font(draw, line1, x1 - x0 - logo_w, f1.size, False)
        _draw_text(draw, (x0, y), shown, f1, muted_color)
    if line2:
        _, shown = _fit_font(draw, line2, x1 - x0 - logo_w, f2.size, True)
        _draw_text(draw, (x0, y + int(f1.size * 1.3)), shown, f2, text_color)
    if logo_img is not None:
        canvas.paste(logo_img, (x1 - logo_img.width, mid_y - logo_img.height // 2), logo_img)


def _draw_minimal(canvas, box, cfg, base_size, text_color):
    """纯净细边：底部居中一行文字。"""
    draw = ImageDraw.Draw(canvas)
    x0, y0, x1, y1 = box
    text = cfg.title or cfg.signature or cfg.subtitle
    if not text:
        return
    font, shown = _fit_font(draw, text, (x1 - x0) * 0.9, int(base_size * 0.85), False)
    w = _text_w(draw, shown, font)
    _draw_text(draw, ((x0 + x1) / 2 - w / 2, (y0 + y1) / 2 - font.size * 0.6),
               shown, font, text_color)


def _solve_photo_ratio(image_path: str, cfg: FrameConfig, exif: Optional[dict],
                       max_edge: int) -> float:
    """求照片该裁成什么比例，才能让**整个成品**（含边框、参数条）接近目标比例。

    边框宽度本身取决于照片短边，所以这是个隐式方程 —— 用低分辨率渲染迭代几次
    既准又便宜（成品比例在缩放前后是同一个比值）。误差收敛到 0.3% 以内。
    """
    target = transform.RATIO_MAP.get(cfg.transform.ratio) if cfg.transform else None
    if not target:
        return 0.0
    ratio = target
    for _ in range(7):
        probe_tf = replace(cfg.transform, ratio="orig", target_ratio=ratio)
        small = render(image_path, replace(cfg, transform=probe_tf),
                       exif=exif, max_edge=380, _no_fit=True)
        actual = small.width / float(small.height)
        if actual <= 0:
            break
        if abs(actual - target) / target < 0.003:
            break
        ratio *= target / actual
    return ratio


def render(image_path: str, cfg: FrameConfig, exif: Optional[dict] = None,
           max_edge: int = 0, _no_fit: bool = False,
           info: Optional[dict] = None) -> Image.Image:
    """渲染单张照片。max_edge > 0 时先把照片缩到该长边（预览用）。

    返回 RGB 图像；失败抛异常，由调用方处理。
    info 给定时回填本次的背景亮度与文字配色判定（供界面显示 / 测试断言）。
    """
    preset = presets.PRESETS.get(cfg.style) or presets.PRESETS[presets.DEFAULT_STYLE]
    if exif is None:
        exif = read_exif(image_path)
    exif = _merge_exif(exif, cfg.manual_exif)

    photo = open_image(image_path, max_edge=max_edge)
    if max_edge and max(photo.size) > max_edge:
        ratio = max_edge / max(photo.size)
        photo = photo.resize((max(1, int(photo.width * ratio)), max(1, int(photo.height * ratio))),
                             Image.LANCZOS)

    # 几何调整（旋转/裁切）与滤镜都作用在照片本身，边框/文字在此之后绘制。
    # 放在缩放到 max_edge 之后做：预览在千像素级处理，24MP 的旋转与调色开销被省掉。
    # 「整个成品」比例：先反解出照片的裁切比例，再交给 transform 执行
    if (not _no_fit) and getattr(cfg, "ratio_scope", "frame") == "frame" \
            and cfg.transform is not None:
        solved = _solve_photo_ratio(image_path, cfg, exif, max_edge)
        if solved > 0:
            cfg = replace(
                cfg, transform=replace(cfg.transform, target_ratio=solved))

    photo = transform.apply(photo, cfg.transform)
    photo = filters.apply(photo, cfg.filter_key, cfg.filter_strength)

    pw, ph = photo.size
    short = min(pw, ph)
    scale = short / 1600.0  # 阴影等效果参数的缩放基准

    pad_top = int(short * preset["pad"][0] * cfg.pad_scale)
    pad_side = int(short * preset["pad"][1] * cfg.pad_scale)
    pad_bot = int(short * preset["pad"][2] * cfg.pad_scale)

    frame_w = pw + pad_side * 2
    frame_h = ph + pad_top + pad_bot
    photo_pos = (pad_side, pad_top)

    # 底部文字区（几何先算好，后面两处要用）
    band_box = (pad_side + int(short * 0.012), photo_pos[1] + ph + int(short * 0.010),
                frame_w - pad_side - int(short * 0.012), frame_h - int(short * 0.012))
    layout = preset["layout"]

    # 背景 —— 先拿到纯背景，立刻采样文字区亮度（贴照片后会有投影污染）
    canvas = _background(photo, (frame_w, frame_h), preset["bg"], preset.get("color"), cfg.bg_dim)
    bg_lum = _sample_bg_luminance(canvas, band_box)
    scheme = _resolve_text_scheme(cfg, bg_lum)
    text_color = scheme["text"]
    muted_color = scheme["muted"]

    # 照片（圆角 + 投影）
    radius = int(short * preset["radius"])
    _paste_photo_with_shadow(canvas, photo, photo_pos, radius,
                             cfg.photo_shadow and preset["shadow"], scale)

    base_size = max(11, int(short * 0.021))
    brand = exif_reader.brand_of(exif.get("make", ""), exif.get("model", ""))

    # logo：自定义图片 > 机型图片 > 品牌图片 > 品牌文字
    logo_img = None
    if preset["logo"] != "none" and cfg.logo_mode != "none":
        logo_h = int(base_size * 1.5)
        if cfg.logo_mode == "custom":
            # 选了「自定义」就只认自定义：没选文件时不回退到自动识别。
            # 否则会出现"我明明选了自定义，却还是显示识别结果"的困惑。
            if cfg.logo_path:
                try:
                    logo = Image.open(cfg.logo_path).convert("RGBA")
                    logo = logo.resize((max(1, int(logo.width * logo_h / logo.height)), logo_h),
                                       Image.LANCZOS)
                    logo_img = _tint_logo(logo, cfg.logo_tint)
                except Exception:
                    logo_img = None
        else:
            # auto 先解析成具体黑/白，再由 _load_logo_image 决定用变体还是染色
            names = _logo_names(exif)
            logo_img = _load_logo_image(
                names, _resolve_logo_tint(cfg.logo_tint, text_color), logo_h)
            if logo_img is None and brand:
                # 素材库里没有的品牌（Canon / 奥林巴斯 / 适马…）：加粗品牌名兜底
                logo_img = _text_logo_image(brand, int(base_size * 1.15), text_color)

    # logo 宽度上限：机型 logo（如 "Nikon Z6III"）比品牌 logo 宽得多，
    # 不限宽会把右侧参数条挤到压住左侧标题
    band_w = band_box[2] - band_box[0]
    logo_max_w = int(band_w * 0.24)
    if logo_img is not None and 0 < logo_max_w < logo_img.width:
        ratio = logo_max_w / float(logo_img.width)
        logo_img = logo_img.resize((logo_max_w, max(1, int(logo_img.height * ratio))),
                                   Image.LANCZOS)

    if info is not None:
        info.update({
            "bg_luminance": round(bg_lum, 2),
            "text_color": text_color,
            "muted_color": muted_color,
            "light_text": scheme["light_text"],
            "text_mode": scheme["mode"],
            "label": scheme["label"],
        })

    draw = ImageDraw.Draw(canvas)
    if layout == "band":
        _draw_band(canvas, band_box, exif, cfg, base_size,
                   text_color, muted_color, logo_img)
    elif layout == "polaroid":
        _draw_polaroid(canvas, band_box, exif, cfg, base_size, text_color, muted_color)
    elif layout == "cinema":
        _draw_cinema(canvas, band_box, exif, cfg, base_size, text_color, muted_color, logo_img)
    elif layout == "minimal":
        _draw_minimal(canvas, band_box, cfg, base_size, text_color)

    return canvas.convert("RGB")


def export_target(image_path: str, output_dir: str, fmt: str = "jpg") -> str:
    """导出目标的完整路径（与 export 内部的命名保持一致）。"""
    stem = Path(image_path).stem
    ext = ".png" if fmt == "png" else ".jpg"
    return str(Path(output_dir) / "{}_{}{}".format(stem, "光影框", ext))


def unique_path(path: str) -> str:
    """文件已存在时追加 _2 / _3 序号，避免覆盖。"""
    p = Path(path)
    n = 2
    while p.with_name("{}_{}{}".format(p.stem, n, p.suffix)).exists():
        n += 1
    return str(p.with_name("{}_{}{}".format(p.stem, n, p.suffix)))


def export(image_path: str, cfg: FrameConfig, output_dir: str,
           fmt: str = "jpg", quality: int = 95, max_edge: int = 0,
           conflict: str = "overwrite") -> str:
    """全分辨率渲染并保存，返回输出文件路径。max_edge > 0 时对成品做长边限制。

    conflict：`overwrite` 直接覆盖；`rename` 遇到同名文件自动加序号。
    """
    result = render(image_path, cfg)
    if max_edge and max(result.size) > max_edge:
        ratio = max_edge / max(result.size)
        result = result.resize((max(1, int(result.width * ratio)), max(1, int(result.height * ratio))),
                               Image.LANCZOS)
    out_path = export_target(image_path, output_dir, fmt)
    if conflict == "rename":
        out_path = unique_path(out_path)
    if fmt == "png":
        result.save(out_path, "PNG")
    else:
        result.save(out_path, "JPEG", quality=quality, subsampling=1, optimize=True)
    return out_path
