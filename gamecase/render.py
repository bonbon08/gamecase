"""Rendert DVD-Hüllen-Inlay (Rückseite | Rücken | Vorderseite) und Disc-Labels mit 300 dpi."""
from __future__ import annotations

import colorsys
import shutil
import subprocess
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
from reportlab.graphics.barcode.qr import QrCodeWidget

from .stores import Game

DPI = 300


def mm(v: float) -> int:
    return round(v / 25.4 * DPI)


def pt(v: float) -> int:
    return round(v / 72 * DPI)


# Amaray-Standard-DVD-Hülle: 2 × 129,5 mm + Rücken, Höhe 183 mm
@dataclass
class CaseSpec:
    panel_w: float = 129.5
    height: float = 183.0
    spine: float = 14.0
    bleed: float = 3.0

    @property
    def total_w(self) -> float:
        return 2 * self.panel_w + self.spine


TEXT = {
    "de": dict(sysreq="Systemanforderungen (Minimum)", dev="Entwickler", pub="Publisher",
               rel="Veröffentlicht", langs="Sprachen", feat="Features", disc="Disc", of="von",
               store="Store-Seite", private="Private Sicherungskopie – nicht zum Verkauf",
               usk_from="ab"),
    "en": dict(sysreq="System requirements (minimum)", dev="Developer", pub="Publisher",
               rel="Released", langs="Languages", feat="Features", disc="Disc", of="of",
               store="Store page", private="Private backup copy – not for sale",
               usk_from="age"),
}

# Medium → (Banner, Disc-Aufdruck, Mehrzahl)
MEDIA_LABEL = {"cd": ("CD-ROM", "CD", "CDs"), "dvd": ("DVD-ROM", "DVD", "DVDs"), "dvd-dl": ("DVD-ROM", "DVD", "DVDs")}
STORE_LABEL = {"steam": "STEAM", "gog": "GOG.COM", "itch": "ITCH.IO"}
USK_COLORS = {0: "#ffffff", 6: "#ffe600", 12: "#00a651", 16: "#0094d8", 18: "#e2001a"}


# --------------------------------------------------------------------------- Fonts

_FONT_CANDIDATES = {
    "regular": ["/usr/share/fonts/noto/NotoSans-Regular.ttf", "/usr/share/fonts/TTF/DejaVuSans.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"],
    "medium": ["/usr/share/fonts/noto/NotoSans-Medium.ttf", "/usr/share/fonts/noto/NotoSans-Regular.ttf"],
    "bold": ["/usr/share/fonts/noto/NotoSans-Bold.ttf", "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
             "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"],
    "black": ["/usr/share/fonts/noto/NotoSans-Black.ttf", "/usr/share/fonts/noto/NotoSans-Bold.ttf",
              "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf"],
}
_FC_STYLE = {"regular": "Regular", "medium": "Medium", "bold": "Bold", "black": "Black"}


@lru_cache(None)
def _font_path(weight: str) -> str:
    from pathlib import Path
    for p in _FONT_CANDIDATES[weight]:
        if Path(p).exists():
            return p
    if shutil.which("fc-match"):
        out = subprocess.run(["fc-match", "-f", "%{file}", f"sans:style={_FC_STYLE[weight]}"],
                             capture_output=True, text=True).stdout.strip()
        if out:
            return out
    raise SystemExit("Keine passende Schrift gefunden (Noto Sans oder DejaVu Sans installieren).")


@lru_cache(None)
def font(weight: str, size_px: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(_font_path(weight), max(size_px, 4))


# --------------------------------------------------------------------------- Bild-Helfer

def cover_fit(img: Image.Image, w: int, h: int, focus_y: float = 0.5) -> Image.Image:
    img = img.convert("RGB")
    s = max(w / img.width, h / img.height)
    rs = _resample(img, s)
    r = img.resize((max(w, round(img.width * s)), max(h, round(img.height * s))), rs)
    if s > 1.5 and rs == Image.LANCZOS:   # starkes Hochskalieren: etwas nachschärfen
        r = r.filter(ImageFilter.UnsharpMask(radius=2, percent=60, threshold=2))
    x = (r.width - w) // 2
    y = round((r.height - h) * focus_y)
    return r.crop((x, y, x + w, y + h))


def contain(img: Image.Image, w: int, h: int) -> Image.Image:
    img = img.copy()
    s = min(w / img.width, h / img.height)
    return img.resize((max(1, round(img.width * s)), max(1, round(img.height * s))), _resample(img, s))


def palette(img: Image.Image | None) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """(dunkle Grundfarbe, kräftige Akzentfarbe) aus einem Bild ableiten."""
    if img is None:
        return (20, 22, 28), (200, 60, 40)
    small = img.convert("RGB").resize((64, 64))
    q = small.quantize(8, method=Image.Quantize.MEDIANCUT).convert("RGB")
    colors = sorted(q.getcolors(64 * 64), reverse=True)
    avg = small.resize((1, 1), Image.BOX).getpixel((0, 0))
    h, l, s = colorsys.rgb_to_hls(*[c / 255 for c in avg])
    base = tuple(round(c * 255) for c in colorsys.hls_to_rgb(h, min(l, 0.13), min(s * 0.9, 0.55)))

    def vivid(c):
        hh, ll, ss = colorsys.rgb_to_hls(*[x / 255 for x in c[1]])
        return ss * (1 - abs(ll - 0.5) * 1.6) * (c[0] ** 0.3)
    best = max(colors, key=vivid)[1]
    hh, ll, ss = colorsys.rgb_to_hls(*[x / 255 for x in best])
    ll = min(max(ll, 0.45), 0.6)
    while True:   # Akzent muss auf dunklem Grund lesbar sein (reines Blau ist sonst zu dunkel)
        accent = tuple(round(c * 255) for c in colorsys.hls_to_rgb(hh, ll, max(ss, 0.55)))
        if luminance(accent) > 0.3 or ll >= 0.85:
            return base, accent
        ll += 0.03


def luminance(rgb) -> float:
    def ch(c):
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _resample(img: Image.Image, scale: float) -> int:
    """Pixel-Art (kleines Bild, wenige Farben) hart vergrößern statt weichzeichnen."""
    if scale > 2 and max(img.size) <= 400:
        colors = img.convert("RGB").getcolors(256)
        if colors is not None:
            return Image.NEAREST
    return Image.LANCZOS


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines = []
    for para in text.split("\n"):
        cur = ""
        for word in para.split():
            test = f"{cur} {word}".strip()
            if f.getlength(test) <= width:
                cur = test
            else:
                if cur:
                    lines.append(cur)
                while f.getlength(word) > width:   # überlange Wörter hart umbrechen
                    i = len(word)
                    while i > 1 and f.getlength(word[:i]) > width:
                        i -= 1
                    lines.append(word[:i])
                    word = word[i:]
                cur = word
        lines.append(cur)
    return [l for l in lines if l is not None]


def fit_text_block(text: str, weight: str, max_pt: float, min_pt: float, width: int, max_h: int,
                   leading: float = 1.32):
    """Größte Schrift, bei der der Text in width×max_h passt; sonst kürzen mit „…“."""
    size = max_pt
    while True:
        f = font(weight, pt(size))
        lh = round(pt(size) * leading)
        lines = wrap(text, f, width)
        if len(lines) * lh <= max_h or size <= min_pt:
            break
        size -= 0.25
    max_lines = max(1, max_h // lh)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while lines[-1] and f.getlength(lines[-1] + " …") > width:
            lines[-1] = lines[-1].rsplit(" ", 1)[0] if " " in lines[-1] else lines[-1][:-1]
        lines[-1] += " …"
    return f, lh, lines


def draw_lines(d: ImageDraw.ImageDraw, xy, lines, f, lh, fill, align="left", width=0, shadow=None):
    x, y = xy
    for line in lines:
        lx = x
        if align == "center":
            lx = x + (width - f.getlength(line)) / 2
        elif align == "right":
            lx = x + width - f.getlength(line)
        if shadow:
            d.text((lx + 3, y + 3), line, font=f, fill=shadow)
        d.text((lx, y), line, font=f, fill=fill)
        y += lh
    return y


def rounded_paste(base: Image.Image, img: Image.Image, xy, radius: int, border=None, bw: int = 0):
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width - 1, img.height - 1), radius, fill=255)
    base.paste(img, xy, mask)
    if border:
        ImageDraw.Draw(base).rounded_rectangle(
            (xy[0], xy[1], xy[0] + img.width - 1, xy[1] + img.height - 1), radius, outline=border, width=bw)


def qr_image(data: str, size: int) -> Image.Image:
    w = QrCodeWidget(data, barLevel="M")
    w.draw()
    q = w.qr
    n = q.getModuleCount()
    quiet = 2
    img = Image.new("L", (n + 2 * quiet, n + 2 * quiet), 255)
    px = img.load()
    for r in range(n):
        for c in range(n):
            if q.isDark(r, c):
                px[c + quiet, r + quiet] = 0
    return img.resize((size, size), Image.NEAREST).convert("RGB")


def age_badge(age: int, is_usk: bool, size: int, lang: str) -> Image.Image:
    known = min(USK_COLORS, key=lambda k: abs(k - age))
    color = USK_COLORS[known] if is_usk else "#2b2b2b"
    fg = "#000000" if color in ("#ffffff", "#ffe600") else "#ffffff"
    b = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(b)
    d.rounded_rectangle((0, 0, size - 1, size - 1), size // 8, fill=color, outline="#000000", width=max(2, size // 40))
    top = "USK" if is_usk else ""
    if top:
        f = font("bold", round(size * 0.2))
        d.text((size / 2, size * 0.2), top, font=f, fill=fg, anchor="mm")
    f = font("black", round(size * (0.5 if is_usk else 0.55)))
    d.text((size / 2, size * (0.6 if is_usk else 0.5)), str(age) + ("" if is_usk else "+"), font=f, fill=fg, anchor="mm")
    return b


def text_with_tracking(d, xy, text, f, fill, tracking_px, anchor_right=False):
    widths = [f.getlength(ch) for ch in text]
    total = sum(widths) + tracking_px * (len(text) - 1)
    x, y = xy
    if anchor_right:
        x -= total
    for ch, w in zip(text, widths):
        d.text((x, y), ch, font=f, fill=fill)
        x += w + tracking_px
    return total


# --------------------------------------------------------------------------- Inlay

def landscape_front(g: Game, title: str, w: int, h: int, bleed: int, base) -> Image.Image:
    """Front für Querformat-Cover (typisch itch.io 630x500): unscharfer Hintergrund,
    Cover als „Bild im Bild“ mit Schatten, Titel darunter."""
    bg = cover_fit(g.cover, w, h).filter(ImageFilter.GaussianBlur(mm(4)))
    bg = ImageEnhance.Brightness(bg).enhance(0.45)
    out = bg.convert("RGBA")
    inner = w - bleed - mm(14)
    art = contain(g.cover.convert("RGB"), inner, round(h * 0.55))
    ax, ay = mm(7) + (inner - art.width) // 2, round(h * 0.16)
    shadow = Image.new("RGBA", (art.width + mm(8), art.height + mm(8)), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((mm(4), mm(4), mm(4) + art.width, mm(4) + art.height), mm(2),
                                             fill=(0, 0, 0, 200))
    shadow = shadow.filter(ImageFilter.GaussianBlur(mm(2)))
    out.alpha_composite(shadow, (ax - mm(4), ay - mm(2)))
    rounded_paste(out, art.convert("RGBA"), (ax, ay), mm(1.5), border=(255, 255, 255), bw=4)
    d = ImageDraw.Draw(out)
    ty = ay + art.height + mm(10)
    if g.logo is not None and g.logo.mode in ("RGBA", "LA", "P"):
        logo = g.logo.convert("RGBA")
        logo = contain(logo.crop(logo.getbbox() or (0, 0, *logo.size)), inner, mm(30))
        out.alpha_composite(logo, (mm(7) + (inner - logo.width) // 2, ty))
    else:
        f, lh, lines = fit_text_block(title.upper(), "black", 30, 12, inner, h - ty - mm(22), 1.08)
        draw_lines(d, (mm(7), ty), lines, f, lh, "#ffffff", "center", inner, shadow=(0, 0, 0))
    return out.convert("RGB")


def render_inlay(g: Game, spec: CaseSpec, discs: int = 1, lang: str = "de", banner: bool = True,
                 spine_up: bool = True, title: str | None = None, front_age: bool = True,
                 media: str = "dvd") -> Image.Image:
    T = TEXT[lang]
    title = title or g.title
    B, PW, S, H = mm(spec.bleed), mm(spec.panel_w), mm(spec.spine), mm(spec.height)
    W_total = 2 * PW + S + 2 * B
    H_total = H + 2 * B
    base, accent = palette(g.cover)

    canvas = Image.new("RGB", (W_total, H_total), base)
    d = ImageDraw.Draw(canvas)

    # ---------------------------------------------------------- Vorderseite
    fx0 = B + PW + S                        # Beginn Vorderseite (Falz)
    fw = PW + B                             # inkl. Beschnitt rechts
    art_top = B + mm(11.6) if banner else 0
    if g.cover and g.cover.width / g.cover.height > 0.85:
        canvas.paste(landscape_front(g, title, fw, H_total - art_top, B, base), (fx0, art_top))
    elif g.cover:
        canvas.paste(cover_fit(g.cover, fw, H_total - art_top, 0.2), (fx0, art_top))
    else:
        canvas.paste(Image.new("RGB", (fw, H_total), base), (fx0, 0))
        f, lh, lines = fit_text_block(title, "black", 40, 14, PW - mm(20), mm(80))
        draw_lines(d, (fx0 + mm(10), mm(60)), lines, f, lh, "#ffffff")

    if banner:
        bh = mm(11)
        strip = Image.new("RGBA", (fw, B + bh), (0, 0, 0, 215))
        canvas.paste(strip, (fx0, 0), strip)
        cy = B + bh // 2
        pc_f = font("black", pt(17))
        bx = fx0 + mm(5)
        d.rounded_rectangle((bx, cy - mm(3.6), bx + mm(12), cy + mm(3.6)), mm(1), fill="#ffffff")
        d.text((bx + mm(6), cy), "PC", font=pc_f, fill="#000000", anchor="mm")
        d.text((bx + mm(15), cy), MEDIA_LABEL[media][0], font=font("bold", pt(12)), fill="#ffffff", anchor="lm")
        sf = font("bold", pt(10))
        text_with_tracking(d, (fx0 + PW - mm(5), cy - pt(10) * 0.62), STORE_LABEL[g.store], sf,
                           accent, pt(10) * 0.18, anchor_right=True)
        d.rectangle((fx0, B + bh, fx0 + fw, B + bh + mm(0.6)), fill=accent)

    if g.age is not None and front_age:
        bs = mm(13)
        badge = age_badge(g.age, g.age_is_usk, bs, lang)
        canvas.paste(badge, (fx0 + mm(5), B + H - mm(5) - bs), badge)

    # ---------------------------------------------------------- Rücken
    sx0 = B + PW
    sp = Image.new("RGB", (S, H_total), base)
    grad = Image.linear_gradient("L").resize((S, H_total)).rotate(0)
    sp = Image.composite(Image.new("RGB", sp.size, tuple(min(255, int(c * 1.6) + 10) for c in base)), sp,
                         grad.point(lambda v: v // 4))
    canvas.paste(sp, (sx0, 0))
    d.rectangle((sx0, 0, sx0 + S, B + mm(1.2)), fill=accent)
    d.rectangle((sx0, H_total - B - mm(1.2), sx0 + S, H_total), fill=accent)

    box = min(S - mm(3), mm(10))
    by = B + mm(5)
    d.rounded_rectangle((sx0 + (S - box) // 2, by, sx0 + (S + box) // 2, by + round(box * 0.72)),
                        mm(0.8), fill="#ffffff")
    d.text((sx0 + S / 2, by + box * 0.36), "PC", font=font("black", round(box * 0.55)), fill="#000000", anchor="mm")
    top_reserved = by + box + mm(4) - B

    bottom_txt = STORE_LABEL[g.store]
    if discs > 1:
        bottom_txt = f"{discs} {MEDIA_LABEL[media][2]}  ·  {bottom_txt}"
    bf = font("bold", min(pt(7), round(S * 0.32)))
    bl = round(bf.getlength(bottom_txt)) + 4
    lbl = Image.new("RGBA", (bl, round(bf.size * 1.4)), (0, 0, 0, 0))
    ImageDraw.Draw(lbl).text((0, 0), bottom_txt, font=bf, fill=(255, 255, 255, 190))
    lbl = lbl.rotate(90 if spine_up else -90, expand=True)
    canvas.paste(lbl, (sx0 + (S - lbl.width) // 2, B + H - mm(5) - lbl.height), lbl)
    bottom_reserved = lbl.height + mm(9)

    avail = H - top_reserved - bottom_reserved
    size = round(S * 0.62)
    while size > 10 and font("black", size).getlength(title) > avail:
        size -= 2
    tf = font("black", size)
    ascent, descent = tf.getmetrics()
    tl = Image.new("RGBA", (round(tf.getlength(title)) + 4, ascent + descent), (0, 0, 0, 0))
    ImageDraw.Draw(tl).text((2, 0), title, font=tf, fill="#ffffff")
    tl = tl.rotate(90 if spine_up else -90, expand=True)
    ty = B + top_reserved + (avail - tl.height) // 2
    canvas.paste(tl, (sx0 + (S - tl.width) // 2 + (descent // 3 if spine_up else -descent // 3), ty), tl)

    # ---------------------------------------------------------- Rückseite
    bw = PW + B
    bgsrc = g.background or (g.screenshots[0] if g.screenshots else g.cover)
    if bgsrc:
        bg = cover_fit(bgsrc, bw, H_total, 0.3).filter(ImageFilter.GaussianBlur(mm(1.5)))
        bg = ImageEnhance.Brightness(bg).enhance(0.38)
        canvas.paste(bg, (0, 0))
    shade = Image.linear_gradient("L").resize((bw, H_total))
    dark = Image.new("RGB", (bw, H_total), base)
    region = canvas.crop((0, 0, bw, H_total))
    canvas.paste(Image.composite(dark, region, shade.point(lambda v: 60 + v * 140 // 255)), (0, 0))

    M = mm(8)
    x0, cw = B + M, PW - 2 * M
    y = B + mm(7)

    if g.logo is not None and g.logo.mode in ("RGBA", "LA", "P"):
        logo = g.logo.convert("RGBA")
        logo = logo.crop(logo.getbbox() or (0, 0, logo.width, logo.height))
        logo = contain(logo, mm(95), mm(26))
        glow = Image.new("RGBA", logo.size, (0, 0, 0, 0))
        glow.putalpha(logo.getchannel("A").filter(ImageFilter.GaussianBlur(mm(1.2))).point(lambda v: v * 0.8))
        lx = x0 + (cw - logo.width) // 2
        canvas.paste(glow, (lx, y + mm(0.5)), glow)
        canvas.paste(logo, (lx, y), logo)
        y += logo.height + mm(5)
    else:
        f, lh, lines = fit_text_block(title.upper(), "black", 22, 12, cw, mm(22), 1.1)
        y = draw_lines(d, (x0, y), lines, f, lh, "#ffffff", "center", cw, shadow=(0, 0, 0)) + mm(4)

    # Beschreibung
    if g.description:
        f, lh, lines = fit_text_block(g.description, "regular", 8.5, 6.8, cw, mm(36))
        y = draw_lines(d, (x0, y), lines, f, lh, (235, 235, 235)) + mm(3.5)

    # Screenshots
    shots = g.screenshots[:3]
    if shots:
        gap = mm(2.5)
        sw = (cw - gap * (len(shots) - 1)) // len(shots) if len(shots) == 3 else (cw - gap * 2) // 3
        sh = round(sw * 9 / 16)
        sx = x0 + (cw - (sw * len(shots) + gap * (len(shots) - 1))) // 2
        for s in shots:
            rounded_paste(canvas, cover_fit(s, sw, sh), (sx, y), mm(1.2), border=(255, 255, 255), bw=3)
            sx += sw + gap
        y += sh + mm(5)

    # Fußbereich (fix von unten)
    foot_h = mm(31)
    foot_y = B + H - mm(6) - foot_h

    # Features | Systemanforderungen
    col_gap = mm(4)
    lw = round(cw * 0.42)
    rw = cw - lw - col_gap
    box_h = foot_y - mm(4) - y
    if box_h > mm(20):
        hf = font("bold", pt(7.5))
        d.text((x0, y), T["feat"].upper(), font=hf, fill=accent)
        items = list(dict.fromkeys(g.genres[:3] + g.features))[:9]
        ff = font("regular", pt(6.6))
        fy = y + pt(7.5) * 1.6
        for it in items:
            if fy + pt(6.6) * 1.35 > y + box_h:
                break
            d.ellipse((x0, fy + pt(6.6) * 0.45, x0 + mm(1.1), fy + pt(6.6) * 0.45 + mm(1.1)), fill=accent)
            line = wrap(it, ff, lw - mm(3))[0]
            d.text((x0 + mm(2.4), fy), line, font=ff, fill=(230, 230, 230))
            fy += round(pt(6.6) * 1.4)

        rx = x0 + lw + col_gap
        head = mm(1.5) + pt(6.2) * 1.7
        reqs = g.requirements or [("—", "")]
        size = 6.0
        while True:
            kf, vf = font("bold", pt(size)), font("regular", pt(size))
            lh = round(pt(size) * 1.28)
            rows = [wrap(f"{k}: {v}" if v else k, kf, rw - mm(4)) for k, v in reqs]
            need = round(head + sum(len(r) for r in rows) * lh + (len(rows) - 1) * lh * 0.25 + mm(2.5))
            if need <= box_h or size <= 4.6:
                break
            size -= 0.2
        box_h = min(box_h, need)
        panel = Image.new("RGBA", (rw, box_h), (0, 0, 0, 120))
        canvas.paste(panel, (rx, y), panel)
        d.rounded_rectangle((rx, y, rx + rw, y + box_h), mm(1), outline=(*accent, ), width=2)
        d.text((rx + mm(2), y + mm(1.5)), (g.requirements_title or T["sysreq"]).upper(), font=font("bold", pt(6.2)), fill=accent)
        ry = y + head
        for (k, v), wrapped in zip(reqs, rows):
            if ry + lh > y + box_h - mm(1):
                break
            first = wrapped[0]
            d.text((rx + mm(2), ry), k + ":", font=kf, fill="#ffffff")
            rest_first = first[len(k) + 1:].lstrip()
            d.text((rx + mm(2) + kf.getlength(k + ": "), ry), rest_first, font=vf, fill=(220, 220, 220))
            ry += lh
            for line in wrapped[1:]:
                if ry + lh > y + box_h - mm(1):
                    break
                d.text((rx + mm(2), ry), line, font=vf, fill=(220, 220, 220))
                ry += lh
            ry += round(lh * 0.25)

    # Fußleiste
    d.line((x0, foot_y, x0 + cw, foot_y), fill=(*accent,), width=3)
    fy = foot_y + mm(3)
    qs = mm(19)
    qr = qr_image(g.store_url, qs)
    canvas.paste(qr, (x0 + cw - qs, fy))
    d.text((x0 + cw - qs / 2, fy + qs + mm(1.2)), T["store"], font=font("regular", pt(5)),
           fill=(200, 200, 200), anchor="mt")

    ix = x0
    if g.age is not None:
        bs = mm(14)
        badge = age_badge(g.age, g.age_is_usk, bs, lang)
        canvas.paste(badge, (ix, fy), badge)
        ix += bs + mm(3)
    iw = x0 + cw - qs - mm(3) - ix
    kf, vf = font("bold", pt(6.2)), font("regular", pt(6.2))
    lh = round(pt(6.2) * 1.38)
    info = [(T["dev"], ", ".join(g.developers)), (T["pub"], ", ".join(g.publishers)),
            (T["rel"], g.release), (T["langs"], ", ".join(g.languages[:12]) + (" …" if len(g.languages) > 12 else ""))]
    iy = fy
    for k, v in info:
        if not v.strip():
            continue
        lines = wrap(v, vf, iw - round(kf.getlength(k + ": ")))
        d.text((ix, iy), k + ":", font=kf, fill="#ffffff")
        d.text((ix + kf.getlength(k + ": "), iy), lines[0], font=vf, fill=(215, 215, 215))
        iy += lh
        if len(lines) > 2:
            l2 = lines[1].rstrip(",")
            while vf.getlength(l2 + " …") > iw - kf.getlength(k + ": "):
                l2 = l2.rsplit(" ", 1)[0].rstrip(",")
            lines = [lines[0], l2 + " …"]
        for l in lines[1:2]:
            d.text((ix + kf.getlength(k + ": "), iy), l, font=vf, fill=(215, 215, 215))
            iy += lh

    sid = f"{STORE_LABEL[g.store]} · ID {g.id}"
    d.text((x0, B + H - mm(4.5)), sid, font=font("bold", pt(5.2)), fill=accent, anchor="ls")
    d.text((x0 + cw, B + H - mm(4.5)), T["private"], font=font("regular", pt(5.2)),
           fill=(170, 170, 170), anchor="rs")
    return canvas


# --------------------------------------------------------------------------- Disc-Label

def render_disc(g: Game, n: int, total: int, lang: str = "de", title: str | None = None, media: str = "dvd",
                hub_mm: float = 41.0) -> Image.Image:
    """120-mm-Disc mit 1 mm Beschnitt; außen und Mittelloch transparent."""
    T = TEXT[lang]
    title = title or g.title
    D = mm(122)
    c = D / 2
    base, accent = palette(g.cover)
    src = g.background or g.cover
    art = cover_fit(src, D, D, 0.4) if src else Image.new("RGB", (D, D), base)
    art = art.convert("RGBA")

    # untere Hälfte abdunkeln für Text
    grad = Image.linear_gradient("L").resize((D, D)).point(lambda v: max(0, v - 90) * 255 // 165)
    art = Image.composite(Image.new("RGBA", (D, D), (*base, 255)), art, grad.point(lambda v: v * 0.85))

    d = ImageDraw.Draw(art)
    if g.logo is not None and g.logo.mode in ("RGBA", "LA", "P"):
        logo = g.logo.convert("RGBA")
        logo = contain(logo.crop(logo.getbbox() or (0, 0, *logo.size)), mm(62), mm(14))
        art.paste(logo, (round(c - logo.width / 2), round(c + mm(30.5) - logo.height / 2)), logo)
    else:
        f, lh, lines = fit_text_block(title, "black", 16, 8, mm(70), mm(13), 1.1)
        draw_lines(d, (c - mm(35), c + mm(24)), lines, f, lh, "#ffffff", "center", mm(70), shadow=(0, 0, 0))

    label = f"{T['disc']} {n} {T['of']} {total}" if total > 1 else STORE_LABEL[g.store]
    f = font("bold", pt(9))
    d.rounded_rectangle((c - f.getlength(label) / 2 - mm(3), c + mm(42), c + f.getlength(label) / 2 + mm(3),
                         c + mm(42) + pt(9) * 1.6), mm(2), fill=accent)
    d.text((c, c + mm(42) + pt(9) * 0.8), label, font=f, fill="#000000", anchor="mm")
    d.text((c + mm(29), c), "PC", font=font("black", pt(12)), fill="#ffffff", anchor="mm")
    d.text((c - mm(29), c), MEDIA_LABEL[media][1], font=font("black", pt(12)), fill="#ffffff", anchor="mm")

    mask = Image.new("L", (D, D), 0)
    md = ImageDraw.Draw(mask)
    md.ellipse((0, 0, D - 1, D - 1), fill=255)
    hub = mm(hub_mm) / 2
    md.ellipse((c - hub, c - hub, c + hub, c + hub), fill=0)
    art.putalpha(mask)
    ImageDraw.Draw(art).ellipse((c - hub, c - hub, c + hub, c + hub), outline=(255, 255, 255, 120), width=2)
    return art
