"""
NewsBot वीडियो रेंडरर — 1080x1920 (YouTube Shorts / Instagram Reels / WhatsApp Status)

स्लाइड: शुरुआती शीर्षक → 3-5 पंक्तियाँ → "पूरी ख़बर पढ़ें"
ढाँचे (styles.py): classic (यह), story (बड़ी फ़ोटो + सबटाइटल), breaking (न्यूज़-चैनल जैसा), data (बड़ा अंक), anchor (anchor.py)
पीछे धुंधली फ़ोटो, ऊपर चलती फ़ोटो या वीडियो-क्लिप — हर स्लाइड पर अलग; टेक्स्ट हल्के से उभरता है।
इफ़ेक्ट (effects.py): अलग-अलग हरकत व ट्रांज़िशन, व्हूश, ऊपर प्रगति-पट्टी, सबटाइटल में बोला शब्द, अंक के नीचे रेखा।
आवाज़ (narration) हो तो वीडियो उसकी लंबाई के अनुसार; संगीत assets/music.mp3 हो तो धीमा पीछे।
"""
from __future__ import annotations

import functools
import json
import os
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

import anchor as AN
import effects as FX
import styles as ST

W, H = 1080, 1920
FPS = 30
FADE = 0.4
ROOT = Path(__file__).resolve().parent
FONT_DIR = ROOT / "fonts"
FONTS = {
    "bold": "https://raw.githubusercontent.com/google/fonts/main/ofl/mukta/Mukta-Bold.ttf",
    "semi": "https://raw.githubusercontent.com/google/fonts/main/ofl/mukta/Mukta-SemiBold.ttf",
    "reg": "https://raw.githubusercontent.com/google/fonts/main/ofl/mukta/Mukta-Regular.ttf",
}


def ensure_fonts() -> None:
    if not features.check("raqm"):
        raise RuntimeError("Pillow में raqm नहीं है — हिंदी अक्षर सही नहीं जुड़ेंगे (libraqm इंस्टॉल करें)")
    FONT_DIR.mkdir(exist_ok=True)
    for name, url in FONTS.items():
        p = FONT_DIR / f"{name}.ttf"
        if not p.exists() or p.stat().st_size < 10000:
            urllib.request.urlretrieve(url, p)


@functools.lru_cache(maxsize=256)
def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / f"{kind}.ttf"), size, layout_engine=ImageFont.Layout.RAQM)


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = (h or "#c0392b").lstrip("#")
    if len(h) != 6:
        h = "c0392b"
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int, max_lines: int) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if f.getlength(test) <= width or not cur:
            cur = test
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while lines[-1] and f.getlength(lines[-1] + "…") > width:
            lines[-1] = lines[-1].rsplit(" ", 1)[0] if " " in lines[-1] else lines[-1][:-1]
        lines[-1] += "…"
    return lines


def fit_text(text: str, kind: str, start: int, minimum: int, width: int, max_lines: int):
    """सबसे बड़ा फ़ॉन्ट जिसमें पाठ max_lines में आ जाए"""
    size = start
    while size >= minimum:
        f = font(kind, size)
        lines = wrap(text, f, width, 99)
        if len(lines) <= max_lines:
            return f, lines
        size -= 4
    f = font(kind, minimum)
    return f, wrap(text, f, width, max_lines)


def fit_height(text: str, kind: str, start: int, minimum: int, width: int, max_lines: int, max_h: int,
               spacing: float, pad: int):
    """सबसे बड़ा फ़ॉन्ट जिसमें पाठ दी गई ऊँचाई (पंक्तियाँ × पंक्ति-ऊँचाई + pad) में आ जाए"""
    size = start
    while size >= minimum:
        f = font(kind, size)
        lines = wrap(text, f, width, 99)
        if len(lines) <= max_lines and len(lines) * int(size * spacing) + pad <= max_h:
            return f, lines
        size -= 4
    f = font(kind, minimum)
    fit = max(1, min(max_lines, (max_h - pad) // max(1, int(minimum * spacing))))
    return f, wrap(text, f, width, fit)


def draw_pin(d: ImageDraw.ImageDraw, cx: int, cy: int, size: int, color=(255, 255, 255)) -> None:
    """नक्शे वाला पिन (गोला + नीचे नोक), बीच में छेद"""
    r = size * 0.36
    top = cy - size * 0.5
    d.ellipse((cx - r, top, cx + r, top + 2 * r), fill=color)
    d.polygon([(cx - r * 0.86, top + r * 1.45), (cx + r * 0.86, top + r * 1.45), (cx, cy + size * 0.5)], fill=color)
    hr = r * 0.42
    d.ellipse((cx - hr, top + r - hr, cx + hr, top + r + hr), fill=(0, 0, 0, 0))


def cover(img: Image.Image, w: int, h: int, smart: bool = True) -> Image.Image:
    """भरकर काटना — काफ़ी हिस्सा कटे तो चेहरे बचाकर (सिर न कटे)"""
    r = max(w / img.width, h / img.height)
    if smart and (img.width * r - w > img.width * r * 0.08 or img.height * r - h > img.height * r * 0.08):
        from focal import smart_crop
        return smart_crop(img, w, h)
    img = img.resize((max(w, int(img.width * r + 0.5)), max(h, int(img.height * r + 0.5))), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def rounded(img: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width, img.height), radius, fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out


CARD_W, CARD_H, CARD_X, CARD_Y = 984, 554, 48, 216
FULL_W, FULL_H = W, 1240  # story/breaking: फ़ोटो ऊपर से इतनी, नीचे धीरे-धीरे अँधेरे में घुलती
YELLOW_RGB = ST.YELLOW

# नीचे की पट्टी (बैनर): डैशबोर्ड/Telegram से चुनी फ़ोटो, वीडियो या टेक्स्ट — पूरे Short में एक जगह।
# इसके नीचे (~320px) YouTube/Instagram अपना शीर्षक-कैप्शन दिखाते हैं, इसलिए पट्टी उससे ऊपर।
BANNER_X, BANNER_W = 48, W - 96
BANNER_BOTTOM = 1600
BANNER_MIN_H, BANNER_MAX_H = 150, 300
LABEL_H = 44  # "विज्ञापन" की छोटी पट्टी (पैनल के ठीक ऊपर)
TEXT_LIMIT = 1800  # बैनर न हो तो टेक्स्ट यहाँ तक जा सकता है

MOTIONS = FX.OLD_MOTIONS  # render_long.py (लंबे वीडियो) यही पुरानी हरकतें इस्तेमाल करता है


class Slides:
    """हर स्लाइड तीन परतों में: पृष्ठभूमि (धुंधली फ़ोटो) + चलती फ़ोटो/क्लिप (ffmpeg) + टेक्स्ट (पारदर्शी PNG)"""

    def __init__(self, brand: dict, has_card: bool, date: str, tag: str, limit: int = TEXT_LIMIT, style: str = "classic",
                 captions: bool = False):
        self.style = style
        self.captions = captions  # story: बोले शब्द सबटाइटल में — तब बीच की स्लाइडों पर पंक्ति नहीं
        self.limit = limit  # टेक्स्ट इससे नीचे न जाए (बैनर हो तो उसके ऊपर तक)
        self.cap_y = min(1400, limit - 140)  # सबटाइटल का बीच (story)
        zb = min(limit, 1560)
        self.ticker_y = zb - 64  # breaking की टिकर-पट्टी
        self.lt_bottom = self.ticker_y - 16  # लोअर-थर्ड का निचला किनारा
        self.brand = brand
        self.color = hex_rgb(brand.get("color", ""))
        self.date = date
        self.tag = tag
        self.has_card = has_card
        self.mark = None
        self.logo = None
        if brand.get("logo_img") is not None:
            lg = brand["logo_img"].convert("RGBA")
            lg.thumbnail((220, 88))
            self.logo = lg

    def background(self, still: Image.Image | None) -> Image.Image:
        if still is not None:
            bg = cover(still.convert("RGB"), W, H, smart=False).filter(ImageFilter.GaussianBlur(28))
            bg = Image.blend(bg, Image.new("RGB", (W, H), (8, 10, 16)), 0.62).convert("RGBA")
        else:
            bg = Image.new("RGB", (W, H), (14, 17, 26))
            d = ImageDraw.Draw(bg)
            for y in range(H):
                k = y / H
                d.line([(0, y), (W, y)], fill=tuple(int(c * (0.35 - 0.25 * k)) + 10 for c in self.color))
            bg = bg.convert("RGBA")
        if self.has_card and self.style in ("story", "breaking"):
            return bg.convert("RGB")
        if self.has_card:  # फ़ोटो-कार्ड की छाया
            shadow = Image.new("RGBA", (CARD_W + 40, CARD_H + 40), (0, 0, 0, 0))
            ImageDraw.Draw(shadow).rounded_rectangle((20, 26, shadow.width - 20, shadow.height - 14), 32, fill=(0, 0, 0, 150))
            bg.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)), (CARD_X - 20, CARD_Y - 20))
        return bg.convert("RGB")

    def base(self, idx: int, total: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        if self.style in ("story", "breaking"):
            return self.base_full(idx, total)
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        x = 48
        if self.logo:
            im.alpha_composite(self.logo, (48, 102 - self.logo.height // 2))
            x = 48 + self.logo.width + 18
        d.text((x, 104), self.brand.get("name", ""), font=font("bold", 50), fill="white", anchor="lm")
        d.text((W - 48, 104), self.date, font=font("reg", 34), fill=(225, 228, 235), anchor="rm")
        d.rectangle((48, 150, W - 48, 156), fill=self.color)
        gap, bw = 10, (W - 96 - 10 * (total - 1)) / total
        for i in range(total):
            x0 = 48 + i * (bw + gap)
            d.rounded_rectangle((x0, H - 92, x0 + bw, H - 82), 5, fill=self.color if i <= idx else (255, 255, 255, 70))
        return im, d

    def hook(self, text: str, idx: int, total: int) -> Image.Image:
        if self.style != "classic":
            return getattr(self, f"hook_{self.style}")(text, idx, total)
        im, d = self.base(idx, total)
        y = 840 if self.has_card else 600
        if self.tag:
            self._pill(d, 48, y, self.tag, 40)
            y += 110
        if self.limit < TEXT_LIMIT:
            f, lines = fit_height(text, "bold", 92, 52, W - 110, 6, self.limit - y, 1.32, 0)
        else:
            f, lines = fit_text(text, "bold", 92, 60, W - 110, 6)
        lh = int(f.size * 1.32)
        for ln in lines:
            d.text((52, y), ln, font=f, fill="white", stroke_width=2, stroke_fill=(0, 0, 0))
            y += lh
        return im

    def point(self, text: str, n: int, of: int, idx: int, total: int) -> Image.Image:
        if self.style in ("story", "breaking"):
            return getattr(self, f"point_{self.style}")(text, n, of, idx, total)
        im, d = self.base(idx, total)
        if self.limit < TEXT_LIMIT:
            t0 = 800 if self.has_card else 300
            f, lines = fit_height(text, "semi", 74, 44, W - 180, 7, self.limit - t0, 1.36, 120)
        else:
            f, lines = fit_text(text, "semi", 74, 50, W - 180, 7)
        lh = int(f.size * 1.36)
        box_h = len(lines) * lh + 120
        top = max(820, 1040 - box_h // 2) if self.has_card else max(300, 900 - box_h // 2)
        if self.limit < TEXT_LIMIT:  # बैनर के ऊपर ही रहे
            top = max(800 if self.has_card else 300, min(top, self.limit - box_h))
        card = Image.new("RGBA", (W - 96, box_h), (0, 0, 0, 0))
        ImageDraw.Draw(card).rounded_rectangle((0, 0, card.width, card.height), 30, fill=(255, 255, 255, 238))
        im.alpha_composite(card, (48, top))
        d.rounded_rectangle((48, top, 60, top + box_h), 6, fill=self.color)
        d.text((W - 80, top + 34), f"{n}/{of}", font=font("bold", 34), fill=self.color, anchor="ra")
        y = top + 64
        for ln in lines:
            d.text((90, y), ln, font=f, fill=(22, 26, 34))
            y += lh
        return im

    # ── story / breaking: फ़ोटो ऊपर से, उस पर टेक्स्ट ─────────────────────────────────
    def base_full(self, idx: int, total: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        top = Image.new("L", (1, 300), 0)
        for y in range(300):
            top.putpixel((0, y), int(170 * (1 - y / 300) ** 1.4))
        shade = Image.new("RGBA", (W, 300), (0, 0, 0, 255))
        shade.putalpha(top.resize((W, 300)))
        im.alpha_composite(shade, (0, 0))
        d = ImageDraw.Draw(im)
        x = 44
        if self.logo:
            lg = self.logo.copy()
            lg.thumbnail((170, 70))
            im.alpha_composite(lg, (44, 92 - lg.height // 2))
            x = 44 + lg.width + 14
        d.text((x, 94), self.brand.get("name", ""), font=font("bold", 44), fill="white", anchor="lm", stroke_width=2, stroke_fill=(0, 0, 0))
        d.text((W - 44, 94), self.date, font=font("semi", 32), fill=(235, 237, 242), anchor="rm", stroke_width=2, stroke_fill=(0, 0, 0))
        gap, bw = 10, (W - 96 - 10 * (total - 1)) / total
        for i in range(total):
            x0 = 48 + i * (bw + gap)
            d.rounded_rectangle((x0, H - 92, x0 + bw, H - 82), 5, fill=self.color if i <= idx else (255, 255, 255, 70))
        if self.style == "breaking":
            tf = font("bold", 44)
            label = "ब्रेकिंग न्यूज़"
            tw = int(tf.getlength(label))
            d.rounded_rectangle((44, 168, 44 + tw + 96, 238), 12, fill=(210, 20, 30))
            d.text((44 + 74, 203), label, font=tf, fill="white", anchor="lm")
        return im, d

    def _pill(self, d, x, y, text, size=40, fill=None):
        """ज़िले की पट्टी — आगे 📍 जैसा छोटा निशान"""
        tf = font("bold", size)
        tw = int(tf.getlength(text))
        h = size + 30
        pin = int(size * 0.62)
        d.rounded_rectangle((x, y, x + tw + 48 + pin + 10, y + h), h // 2, fill=fill or self.color)
        draw_pin(d, x + 22 + pin // 2, y + h // 2, pin)
        d.text((x + 24 + pin + 10, y + h // 2), text, font=tf, fill="white", anchor="lm")
        return y + h

    def hook_story(self, text: str, idx: int, total: int) -> Image.Image:
        im, d = self.base(idx, total)
        bottom = self.cap_y - 170 if self.captions else min(1250, self.limit - 40)
        f, lines = fit_text(text, "bold", 80, 56, W - 150, 4)
        lh = int(f.size * 1.42)
        block = len(lines) * lh
        y = max(330, bottom - block)
        if self.tag:
            self._pill(d, 48, y - 96, self.tag, 38)
        for ln in lines:
            lw = int(f.getlength(ln))
            d.rounded_rectangle((40, y - 6, 40 + lw + 40, y + lh - 14), 14, fill=YELLOW_RGB)
            d.text((60, y + (lh - 20) // 2), ln, font=f, fill=(15, 15, 20), anchor="lm")
            y += lh
        return im

    def point_story(self, text: str, n: int, of: int, idx: int, total: int) -> Image.Image:
        im, d = self.base(idx, total)
        if self.captions:  # बोले शब्द सबटाइटल में आते हैं — यहाँ सिर्फ़ गिनती
            d.text((W - 48, 180), f"{n}/{of}", font=font("bold", 40), fill="white", anchor="ra", stroke_width=3, stroke_fill=(0, 0, 0))
            return im
        f, lines = fit_text(text, "bold", 74, 50, W - 120, 4)
        lh = int(f.size * 1.3)
        y = self.cap_y - len(lines) * lh // 2
        for ln in lines:
            d.text((W // 2, y + lh // 2), ln, font=f, fill="white", anchor="mm", stroke_width=6, stroke_fill=(0, 0, 0))
            y += lh
        return im

    def hook_breaking(self, text: str, idx: int, total: int) -> Image.Image:
        im, d = self.base(idx, total)
        f, lines = fit_text(text, "bold", 70, 50, W - 120, 3)
        lh = int(f.size * 1.32)
        band_h = len(lines) * lh + 56
        y0 = self.lt_bottom - band_h
        d.rectangle((0, y0, W, self.lt_bottom), fill=(200, 16, 28, 245))
        d.rectangle((0, y0, W, y0 + 8), fill=(255, 214, 0, 255))
        if self.tag:
            self._pill(d, 44, y0 - 78, self.tag, 36, fill=(15, 15, 20))
        y = y0 + 30
        for ln in lines:
            d.text((48, y), ln, font=f, fill="white")
            y += lh
        return im

    def point_breaking(self, text: str, n: int, of: int, idx: int, total: int) -> Image.Image:
        im, d = self.base(idx, total)
        f, lines = fit_text(text, "semi", 60, 44, W - 150, 4)
        lh = int(f.size * 1.34)
        band_h = len(lines) * lh + 60
        y0 = self.lt_bottom - band_h
        d.rectangle((0, y0, W, self.lt_bottom), fill=(255, 255, 255, 245))
        d.rectangle((0, y0, 18, self.lt_bottom), fill=(200, 16, 28, 255))
        d.text((W - 40, y0 + 16), f"{n}/{of}", font=font("bold", 32), fill=(200, 16, 28), anchor="ra")
        y = y0 + 30
        for ln in lines:
            d.text((52, y), ln, font=f, fill=(18, 20, 28))
            y += lh
        return im

    def end_full(self, idx: int, total: int) -> Image.Image:
        im, d = self.base(idx, total)
        scrim = Image.new("RGBA", (W, H), (0, 0, 0, 150))
        im = Image.alpha_composite(scrim, im)
        d = ImageDraw.Draw(im)
        cy = min(980, self.limit - 420)
        red = (210, 20, 30) if self.style == "breaking" else self.color
        d.text((W // 2, cy - 150), "हर ख़बर, सबसे पहले", font=font("bold", 76), fill="white", anchor="mm", stroke_width=3, stroke_fill=(0, 0, 0))
        bf = font("bold", 66)
        label = "फ़ॉलो करें"
        bw_ = int(bf.getlength(label)) + 120
        d.rounded_rectangle((W // 2 - bw_ // 2, cy - 60, W // 2 + bw_ // 2, cy + 60), 60, fill=red)
        d.text((W // 2, cy), label, font=bf, fill="white", anchor="mm")
        site = self.brand.get("site", "")
        if site:
            d.text((W // 2, cy + 140), "पूरी ख़बर: " + site, font=font("semi", 50), fill=(255, 255, 255), anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
        d.text((W // 2, cy + 230), "लाइक • शेयर • कमेंट", font=font("semi", 44), fill=(225, 228, 235), anchor="mm")
        return im

    # ── data: बड़ा अंक ─────────────────────────────────────────────────────────────
    def hook_data(self, text: str, idx: int, total: int) -> Image.Image:
        num = ST.pick_number(text)
        if not num:
            self.style = "classic"
            out = self.hook(text, idx, total)
            self.style = "data"
            return out
        im, d = Slides.base(self, idx, total)
        n, unit = num
        y = 820 if self.has_card else 520
        if self.tag:
            y = self._pill(d, 48, y, self.tag, 38) + 20
        room = self.limit - y
        nsize = 230
        nf = font("bold", nsize)
        while (nf.getlength(n) > W - 120 or nsize * 1.08 + 120 + 180 > room) and nsize > 110:
            nsize -= 10
            nf = font("bold", nsize)
        d.text((52, y - nsize * 0.12), n, font=nf, fill=YELLOW_RGB, stroke_width=5, stroke_fill=(0, 0, 0))
        bb = d.textbbox((52, y - nsize * 0.12), n, font=nf, stroke_width=5)
        self.mark = (52, int(bb[3]) + 6, int(bb[2] - 52))  # अंक के नीचे खिंचने वाली रेखा: x, y, चौड़ाई
        y = max(y + int(nsize * 1.08) + 12, self.mark[1] + 34)
        if unit:
            d.text((58, y), unit, font=font("bold", 72), fill="white", stroke_width=2, stroke_fill=(0, 0, 0))
            y += 108
        rest = self.limit - y
        f, lines = fit_height(text, "semi", 56, 40, W - 110, 3, rest, 1.3, 0)
        for ln in lines:
            d.text((54, y), ln, font=f, fill=(235, 238, 245))
            y += int(f.size * 1.3)
        return im

    def end(self, idx: int, total: int) -> Image.Image:
        if self.style in ("story", "breaking"):
            return self.end_full(idx, total)
        im, d = self.base(idx, total)
        o = min(0, self.limit - 30 - 1330)  # बैनर हो तो सब थोड़ा ऊपर
        d.text((W // 2, 1030 + o), "पूरी ख़बर पढ़ें", font=font("bold", 88), fill="white", anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
        site = self.brand.get("site", "")
        if site:
            sf = font("bold", 52)
            sw = int(sf.getlength(site))
            d.rounded_rectangle((W // 2 - sw // 2 - 40, 1120 + o, W // 2 + sw // 2 + 40, 1216 + o), 48, fill=self.color)
            d.text((W // 2, 1168 + o), site, font=sf, fill="white", anchor="mm")
        d.text((W // 2, 1300 + o), "लाइक • शेयर • फ़ॉलो", font=font("semi", 46), fill=(230, 232, 238), anchor="mm")
        return im


def probe_duration(path: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
                         capture_output=True, text=True, check=True).stdout
    return float(json.loads(out)["format"]["duration"])


def durations(hook: str, lines: list[str], audio_len: float | None) -> list[float]:
    weights = [max(2.6, len(l) / 14) for l in lines]
    if audio_len:
        target = audio_len + 1.4 + (len(lines) + 1) * FADE  # कुल (fade की ओवरलैप सहित)
        fixed = 3.0 + 2.6
        rest = max(len(lines) * 2.4, target - fixed)
        s = sum(weights)
        mids = [rest * w / s for w in weights]
        return [3.0] + mids + [2.6]
    return [3.6] + [min(6.0, 2.2 + len(l) / 16) for l in lines] + [3.0]


def video_still(path: str, out: str) -> Image.Image | None:
    """क्लिप का एक फ़्रेम (पृष्ठभूमि के लिए)"""
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "0.5", "-i", path, "-frames:v", "1", out], check=True, timeout=60)
        return Image.open(out)
    except Exception:  # noqa: BLE001
        return None


def sym_label(ov: Image.Image, right: int, top: int) -> Image.Image:
    """फ़ोटो पर ऊपर दाईं ओर "प्रतीकात्मक चित्र" """
    ov = ov.copy()
    d = ImageDraw.Draw(ov)
    f = font("semi", 30)
    text = "प्रतीकात्मक चित्र"
    tw = int(f.getlength(text)) + 36
    d.rounded_rectangle((right - tw, top, right, top + 52), 14, fill=(0, 0, 0, 165))
    d.text((right - tw // 2, top + 27), text, font=f, fill=(255, 255, 255, 240), anchor="mm")
    return ov


def load_media(items: list[dict], tmp: str, cw: int = CARD_W, ch: int = CARD_H) -> list[dict]:
    """[{type, path}] → इस्तेमाल लायक सूची: फ़ोटो की 2x कटिंग, क्लिप का still"""
    out = []
    for i, m in enumerate(items):
        try:
            if m["type"] == "image":
                img = Image.open(m["path"])
                img.load()
                img = img.convert("RGB")
                if img.width < 300:
                    continue
                src = os.path.join(tmp, f"card{i}.jpg")
                cover(img, min(cw * 2, 2160), min(ch * 2, 2480)).save(src, quality=92)
                out.append({"type": "image", "src": src, "still": img, "sym": bool(m.get("sym"))})
            elif m["type"] == "video":
                still = video_still(m["path"], os.path.join(tmp, f"still{i}.jpg"))
                if still is not None:
                    out.append({"type": "video", "src": m["path"], "still": still})
        except Exception:  # noqa: BLE001
            continue
    return out


def video_size(path: str) -> tuple[int, int]:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height:stream_side_data=rotation",
                          "-of", "json", path], capture_output=True, text=True, timeout=60).stdout
    st = (json.loads(out).get("streams") or [{}])[0]
    w, h = int(st.get("width") or 0), int(st.get("height") or 0)
    rot = 0
    for sd in st.get("side_data_list") or []:
        rot = int(sd.get("rotation", 0) or 0)
    return (h, w) if abs(rot) in (90, 270) else (w, h)


def panel_h(aspect: float, bw: int = BANNER_W, hmin: int = BANNER_MIN_H, hmax: int = BANNER_MAX_H) -> int:
    return int(max(hmin, min(hmax, bw / max(aspect, 0.1))))


def label_png(brand: dict, text: str, path: str, bw: int = BANNER_W) -> None:
    """पैनल के ऊपर दाईं ओर छोटी पट्टी — विज्ञापन हो तो "विज्ञापन" (साफ़ पहचान)"""
    im = Image.new("RGBA", (bw, LABEL_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = font("semi", 31)
    tw = int(f.getlength(text)) + 34
    d.rounded_rectangle((bw - tw, 4, bw, LABEL_H - 2), 10, fill=(255, 255, 255, 230))
    d.text((bw - tw // 2, LABEL_H // 2 + 1), text, font=f, fill=(40, 40, 40, 255), anchor="mm")
    im.save(path)


def banner_layer(b: dict, brand: dict, tmp: str, bw: int = BANNER_W, hmin: int = BANNER_MIN_H, hmax: int = BANNER_MAX_H,
                 bottom: int = BANNER_BOTTOM, name: str = "banner") -> dict | None:
    """बैनर का पैनल तैयार: {"kind": "png"|"video", "path", "w", "h", "top", "label"} — न बने तो None
    bw/hmin/hmax/bottom: पैनल की चौड़ाई, ऊँचाई की सीमा और निचला किनारा (एंकर और 16:9 लॉन्ग वीडियो अपने नाप देते हैं)"""
    kind = b.get("kind")
    color = hex_rgb(b.get("bg") or brand.get("color", ""))
    try:
        if kind == "text":
            text = " ".join(str(b.get("text") or "").split())[:160]
            if not text:
                return None
            fg = hex_rgb(b.get("fg") or "#ffffff")
            f, lines = fit_height(text, "bold", 60, 36, bw - 80, 3, min(210, hmax) - 56, 1.3, 0)
            lh = int(f.size * 1.3)
            h = min(hmax, max(hmin, len(lines) * lh + 56))
            im = Image.new("RGBA", (bw, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((0, 0, bw, h), 26, fill=color + (245,))
            d.rounded_rectangle((0, 0, 14, h), 7, fill=(255, 255, 255, 200))
            y = (h - len(lines) * lh) // 2
            for ln in lines:
                d.text((bw // 2 + 7, y + lh // 2), ln, font=f, fill=fg + (255,), anchor="mm")
                y += lh
            path = os.path.join(tmp, f"{name}.png")
            im.save(path)
        elif kind == "image":
            src = Image.open(b["path"])
            src.load()
            src = src.convert("RGB")
            h = panel_h(src.width / src.height, bw, hmin, hmax)
            if abs((src.width / src.height) / (bw / h) - 1) <= 0.12:
                pic = cover(src, bw, h, smart=False)
            else:  # अनुपात अलग — पूरी फ़ोटो बीच में, पीछे उसी की धुंधली परत (कुछ न कटे)
                pic = cover(src, bw, h, smart=False).filter(ImageFilter.GaussianBlur(18))
                pic = Image.blend(pic, Image.new("RGB", pic.size, (10, 12, 18)), 0.35)
                fg = src.copy()
                fg.thumbnail((bw, h), Image.LANCZOS)
                pic.paste(fg, ((bw - fg.width) // 2, (h - fg.height) // 2))
            path = os.path.join(tmp, f"{name}.png")
            rounded(pic, 26).save(path)
        elif kind == "video":
            vw, vh = video_size(b["path"])
            if vw < 32 or vh < 32:
                return None
            h = panel_h(vw / vh, bw, hmin, hmax)
            path = b["path"]
        else:
            return None
    except Exception:  # noqa: BLE001  (ख़राब फ़ाइल — Short बिना पट्टी के बने)
        return None
    h -= h % 2
    lab = None
    if b.get("label"):
        lab = os.path.join(tmp, f"{name}_label.png")
        label_png(brand, str(b["label"])[:30], lab, bw)
    return {"kind": "video" if kind == "video" else "png", "path": path, "w": bw, "h": h, "top": bottom - h, "label": lab}


def overlay_banner(cmd: list[str], fc: list[str], idx: int, last: str, bl: dict, video_len: float, tmp: str,
                   x: int, fps: int, t0: float = 0.0, t1: float | None = None, tag: str = "") -> tuple[int, str]:
    """पट्टी (और "विज्ञापन" लेबल) — t0..t1 के बीच (न दें तो पूरे वीडियो में स्थिर); शॉर्ट, एंकर और लॉन्ग तीनों यही इस्तेमाल करते हैं"""
    bw, bh, by_ = bl.get("w", BANNER_W), bl["h"], bl["top"]
    t1 = video_len if t1 is None else t1
    win = t0 > 0.01 or t1 < video_len - 0.01
    fin = f"fade=t=in:st={t0 + (0.2 if t0 < 0.01 else 0):.3f}:d=0.4:alpha=1"
    fout = f",fade=t=out:st={max(t0, t1 - 0.35):.3f}:d=0.35:alpha=1" if t1 < video_len - 0.01 else ""
    en = f":enable='between(t\\,{t0:.3f}\\,{t1:.3f})'" if win else ""
    if bl["kind"] == "png":
        cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(fps), "-i", bl["path"]]
        fc.append(f"[{idx}:v]format=rgba,{fin}{fout}[bn{tag}]")
        idx += 1
    else:  # वीडियो: बिना आवाज़, बार-बार चले; अनुपात अलग हो तो पीछे धुंधली परत
        cmd += ["-stream_loop", "-1", "-t", f"{video_len:.3f}", "-i", bl["path"]]
        bi = idx
        idx += 1
        bmask = os.path.join(tmp, f"bmask{tag}.png")
        bm = Image.new("L", (bw, bh), 0)
        ImageDraw.Draw(bm).rounded_rectangle((0, 0, bw, bh), 26, fill=255)
        bm.save(bmask)
        cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(fps), "-i", bmask]
        bmi = idx
        idx += 1
        fc.append(f"[{bi}:v]fps={fps},trim=duration={video_len:.3f},setpts=PTS-STARTPTS,setsar=1,split[bv1{tag}][bv2{tag}]")
        fc.append(f"[bv1{tag}]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},boxblur=16:2[bvb{tag}]")
        fc.append(f"[bv2{tag}]scale={bw}:{bh}:force_original_aspect_ratio=decrease,setsar=1[bvf{tag}]")
        fc.append(f"[bvb{tag}][bvf{tag}]overlay=(W-w)/2:(H-h)/2,format=rgba[bvc{tag}]")
        fc.append(f"[bvc{tag}][{bmi}:v]alphamerge,{fin}{fout}[bn{tag}]")
    fc.append(f"[{last}][bn{tag}]overlay={x}:{by_}:eof_action=pass{en}[bo{tag}]")
    last = f"bo{tag}"
    if bl["label"]:
        cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(fps), "-i", bl["label"]]
        fc.append(f"[{idx}:v]format=rgba,{fin}{fout}[lb{tag}]")
        fc.append(f"[{last}][lb{tag}]overlay={x}:{by_ - LABEL_H}:eof_action=pass{en}[bl{tag}]")
        idx += 1
        last = f"bl{tag}"
    fc.append(f"[{last}]format=yuv420p[bfin{tag}]")
    return idx, f"bfin{tag}"


def overlay_banners(cmd: list[str], fc: list[str], idx: int, last: str, bls, video_len: float, tmp: str,
                    x, fps: int) -> tuple[int, str]:
    """एक या कई पट्टियाँ — कई हों तो वीडियो की लंबाई बराबर बाँटकर बारी-बारी (बीच में हल्का fade)।
    x: संख्या, या पट्टी से x निकालने वाला फ़ंक्शन (एंकर/लॉन्ग में पट्टी बीच में)"""
    bls = [b for b in (bls if isinstance(bls, list) else [bls]) if b]
    n = len(bls)
    for k, bl in enumerate(bls):
        xx = x(bl) if callable(x) else x
        if n == 1:
            idx, last = overlay_banner(cmd, fc, idx, last, bl, video_len, tmp, xx, fps)
        else:
            seg = video_len / n
            idx, last = overlay_banner(cmd, fc, idx, last, bl, video_len, tmp, xx, fps,
                                       k * seg, video_len if k == n - 1 else (k + 1) * seg + 0.05, tag=f"_{k}")
    return idx, last


def job_banners(job: dict) -> list[dict]:
    """job की पट्टियाँ: नया NewsBot "banners" (सूची) भेजता है, पुराना सिर्फ़ "banner" """
    l = job.get("banners")
    if not isinstance(l, list) or not l:
        l = [job.get("banner")]
    return [b for b in l if isinstance(b, dict) and b.get("kind") and (b.get("path") or b.get("kind") == "text")][:3]


def post_banners(job: dict, brand: dict, path: str, crf: int, bottom: int, hmax: int = 240) -> None:
    """बने हुए वीडियो पर ऊपर से पट्टी (विज्ञापन/ब्रांडिंग) — नए AI-चित्र वाले ढाँचों के लिए (3D/असली, फ़्लैट, रेखा/चॉक)।
    bottom = पट्टी का निचला किनारा (कैप्शन/साइट-नाम से ऊपर)। कुछ गड़बड़ हो तो वीडियो बिना पट्टी ही रहे।"""
    bns = job_banners(job)
    if not bns or not os.path.exists(path):
        return
    try:
        with tempfile.TemporaryDirectory() as tmp:
            bls = [b for b in (banner_layer(bn, brand, tmp, BANNER_W, BANNER_MIN_H, hmax, bottom, f"banner{k}")
                               for k, bn in enumerate(bns)) if b]
            if not bls:
                return
            vlen = probe_duration(path)
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", path]
            fc: list[str] = []
            idx, last = overlay_banners(cmd, fc, 1, "0:v", bls, vlen, tmp, BANNER_X, FPS)
            script = os.path.join(tmp, "pb.txt")
            with open(script, "w", encoding="utf-8") as f:
                f.write(";\n".join(fc))
            out2 = path + ".pb.mp4"
            subprocess.run(cmd + ["-filter_complex_script", script, "-map", f"[{last}]", "-map", "0:a?", "-c:a", "copy",
                                  "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p",
                                  "-r", str(FPS), "-movflags", "+faststart", "-t", f"{vlen:.3f}", out2], check=True)
            os.replace(out2, path)
            print(f"पट्टी लगी ({len(bls)})", flush=True)
    except Exception as e:  # noqa: BLE001
        print(f"पट्टी नहीं लगी: {e}", flush=True)


def render(job: dict, brand: dict, out_path: str, photo_path: str | None, audio_path: str | None,
           music_path: str | None = None, crf: int = 23, media: list[dict] | None = None) -> float:
    """media = [{"type": "image"|"video", "path": ...}] — न हो तो photo_path अकेली फ़ोटो"""
    ensure_fonts()
    if brand.get("logo_path"):
        try:
            brand = dict(brand, logo_img=Image.open(brand["logo_path"]))
        except Exception:  # noqa: BLE001
            pass
    if not media and photo_path:
        media = [{"type": "image", "path": photo_path, "sym": bool(job.get("symbolic"))}]
    lines = [l for l in job.get("lines", []) if l.strip()][:6]
    total = len(lines) + 2
    audio_len = probe_duration(audio_path) if audio_path else None
    durs = durations(job.get("hook", ""), lines, audio_len)
    if str(job.get("template") or "") in ("scenic_3d", "scenic_real"):   # AI चित्र + हलचल (scenic.py)
        import scenic
        if scenic._cf_ok():
            res = scenic.render_news(job, brand, out_path, audio_path, music_path, durs, str(job["template"])[7:])
            post_banners(job, brand, out_path, crf, 1540)   # कैप्शन (y 1560 से) के ठीक ऊपर
            return res
        print("3D/असली जैसा ढाँचा: Cloudflare कुंजी (CF_ACCOUNT_ID, CF_API_TOKEN) नहीं — फ़्लैट 2D से बना रहे हैं", flush=True)
        job = dict(job, template="flat2d")
    if str(job.get("template") or "").startswith("flat2d"):   # हर पंक्ति का अपना फ़्लैट-वेक्टर AI चित्र (Cloudflare)
        import scenic
        if scenic._cf_ok():
            try:
                res = scenic.render_news(job, brand, out_path, audio_path, music_path, durs, "flat")
                post_banners(job, brand, out_path, crf, 1540)
                return res
            except scenic.NoImages as e:
                print(f"फ़्लैट 2D: {e} — आइकन वाला रूप बना रहे हैं", flush=True)
    if str(job.get("template") or "").startswith(("sketch", "chalk")):   # हर पंक्ति का अपना रेखा-चित्र (Cloudflare)
        import scenic
        if scenic._cf_ok():
            import doodle
            try:
                res = doodle.render_news(job, brand, out_path, audio_path, music_path, durs, str(job.get("template")).startswith("chalk"))
                post_banners(job, brand, out_path, crf, 1760)   # चित्र के नीचे, साइट-नाम से ऊपर
                return res
            except scenic.NoImages as e:
                print(f"रेखा-चित्र: {e} — पुराना स्टिक-फ़िगर रूप बना रहे हैं", flush=True)
    if str(job.get("template") or "").startswith(("flat2d", "sketch", "chalk")):   # फ्लैट 2D एक्सप्लेनर (flat2d_news.py)
        import flat2d_news as F2
        res = F2.render_flat2d(job, brand, out_path, audio_path, music_path, durs, crf)
        post_banners(job, brand, out_path, crf, 1760)
        return res

    if str(job.get("template") or "") == "anchor_circle" and AN.available():  # गोल घेरे में एंकर, पूरी स्क्रीन पर चित्र
        import anchor_circle as AC
        with tempfile.TemporaryDirectory() as tmp:
            bls = [b for b in (banner_layer(bn, brand, tmp, BANNER_W, AN.BANNER_MIN_H, AN.BANNER_MAX_H, AN.BANNER_BOTTOM, f"banner{k}")
                               for k, bn in enumerate(job_banners(job))) if b] or None
            return AC.render_circle(job, brand, out_path, audio_path, music_path, crf, media or [], lines, durs, tmp, font, bls)
    if str(job.get("template") or "") == "anchor_circle":
        job = dict(job, template="auto")
    with tempfile.TemporaryDirectory() as tmp:
        style = ST.choose_style(job, bool(media))
        if style == "anchor" and not AN.available():  # एंकर-क्लिप न हो तो सामान्य ढाँचा
            style = "story" if media else "classic"
        bns = job_banners(job)  # एक या कई पट्टियाँ (कई हों तो बारी-बारी)
        if style == "anchor":  # स्टूडियो में AI एंकर (anchor.py); पट्टी डेस्क पर, शीर्षक-पट्टी के ठीक ऊपर
            abl = [b for b in (banner_layer(bn, brand, tmp, BANNER_W, AN.BANNER_MIN_H, AN.BANNER_MAX_H, AN.BANNER_BOTTOM, f"banner{k}")
                               for k, bn in enumerate(bns)) if b] or None
            return AN.render_anchor(job, brand, out_path, audio_path, music_path, crf,
                                    load_media(media or [], tmp, AN.BOX_W, AN.BOX_H), lines, durs, tmp, font, abl)
        lvl, sd = FX.level(job), FX.seed(job)
        full = style in ("story", "breaking")
        cw, ch, cx, cy = (FULL_W, FULL_H, 0, 0) if full else (CARD_W, CARD_H, CARD_X, CARD_Y)
        mm = load_media(media or [], tmp, cw, ch)
        if full and not mm:
            style, full = "classic", False
            cw, ch, cx, cy = CARD_W, CARD_H, CARD_X, CARD_Y
        bls = [b for b in (banner_layer(bn, brand, tmp, name=f"banner{k}") for k, bn in enumerate(bns)) if b]
        bl = min(bls, key=lambda b: b["top"] - (LABEL_H if b["label"] else 0)) if bls else None  # सबसे ऊँची पट्टी से जगह तय
        limit = bl["top"] - (LABEL_H if bl and bl["label"] else 0) - 26 if bl else TEXT_LIMIT
        paras = [p.strip() for p in str(job.get("narration") or "").split("\n\n") if p.strip()]
        use_caps = style == "story" and bool(audio_len) and bool(paras)
        sl = Slides(brand, bool(mm), job.get("date", ""), job.get("tag", ""), limit, style, use_caps)
        overlays = [sl.hook(job.get("hook", ""), 0, total)]
        overlays += [sl.point(t, i + 1, len(lines), i + 1, total) for i, t in enumerate(lines)]
        overlays.append(sl.end(total - 1, total))
        n = len(overlays)
        # स्लाइड → फ़ोटो/क्लिप: पहली और आख़िरी स्लाइड पर मुख्य फ़ोटो, बीच में बाकी बारी-बारी से
        pick = [0] * n
        if mm:
            for i in range(1, n - 1):
                pick[i] = i % len(mm)
        mask = os.path.join(tmp, "mask.png")
        if full:  # नीचे के 380px धीरे-धीरे पारदर्शी
            mk = Image.new("L", (cw, ch), 255)
            for yy in range(ch - 380, ch):
                ImageDraw.Draw(mk).line([(0, yy), (cw, yy)], fill=int(255 * (ch - yy) / 380))
        else:
            mk = Image.new("L", (CARD_W, CARD_H), 0)
            ImageDraw.Draw(mk).rounded_rectangle((0, 0, CARD_W, CARD_H), 28, fill=255)
        mk.save(mask)

        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        fc, idx = [], 0
        bg_cache: dict[int, str] = {}
        for i, (ov, dur) in enumerate(zip(overlays, durs)):
            frames = max(2, int(round(dur * FPS)))
            m = mm[pick[i]] if mm else None
            key = pick[i] if m else -1
            if key not in bg_cache:
                bp = os.path.join(tmp, f"bg{key}.png")
                sl.background(m["still"] if m else None).save(bp)
                bg_cache[key] = bp
            op = os.path.join(tmp, f"ov{i}.png")
            if m and m.get("sym"):  # स्टॉक/सार्वजनिक फ़ोटो: साफ़ लिखा रहे कि यह असली घटना की नहीं
                ov = sym_label(ov, cx + cw - 22, max(cy + 22, 290))
            ov.save(op)
            vout = "v0m" if (i == 0 and lvl == "full" and sl.mark) else f"v{i}"
            cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", bg_cache[key]]
            ib = idx
            idx += 1
            cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", op]
            io = idx
            idx += 1
            # टेक्स्ट हल्के से उभरे (fade-in) — पहली स्लाइड पर थोड़ा धीरे
            fc.append(f"[{io}:v]format=rgba,fade=t=in:st=0:d={0.5 if i == 0 else 0.3}:alpha=1[o{i}]")
            if m:
                if m["type"] == "image":
                    cmd += ["-i", m["src"]]
                    ic = idx
                    idx += 1
                    z, x, y = FX.motion(i, frames, lvl, sd)
                    fc.append(f"[{ic}:v]zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={cw}x{ch}:fps={FPS},format=rgba[c{i}]")
                else:
                    cmd += ["-i", m["src"]]
                    ic = idx
                    idx += 1
                    fc.append(f"[{ic}:v]scale={cw}:{ch}:force_original_aspect_ratio=increase,crop={cw}:{ch},"
                              f"fps={FPS},trim=duration={dur:.3f},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={dur:.3f},"
                              f"trim=duration={dur:.3f},format=rgba[c{i}]")
                cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", mask]
                im_ = idx
                idx += 1
                fc.append(f"[c{i}][{im_}:v]alphamerge[ca{i}]")
                fc.append(f"[{ib}:v][ca{i}]overlay={cx}:{cy}:shortest=1[b{i}]")
                fc.append(f"[b{i}][o{i}]overlay=0:0:shortest=1,setsar=1,format=yuv420p[{vout}]")
            else:
                fc.append(f"[{ib}:v][o{i}]overlay=0:0:shortest=1,setsar=1,format=yuv420p[{vout}]")
            if vout != f"v{i}":  # आँकड़ा: बड़े अंक के नीचे रेखा खिंचती है (बाएँ से, धीमी होती हुई)
                mx, my, mw = sl.mark
                mp = os.path.join(tmp, "mark.png")
                mi_ = Image.new("RGBA", (mw, 18), (0, 0, 0, 0))
                ImageDraw.Draw(mi_).rounded_rectangle((0, 0, mw, 18), 9, fill=sl.color + (255,), outline=(0, 0, 0, 255), width=3)
                mi_.save(mp)
                cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", mp]
                k = "min(1\\,max(0\\,(t-0.45)/0.4))"
                fc.append(f"[{vout}][{idx}:v]overlay=x='{mx}-w+w*{k}*(2-{k})':y={my}:shortest=1,format=yuv420p[v{i}]")
                idx += 1

        audio_inputs = []
        if audio_path:
            cmd += ["-i", audio_path]
            audio_inputs.append(("voice", idx))
            idx += 1
        if music_path and os.path.exists(music_path):
            cmd += ["-stream_loop", "-1", "-i", music_path]
            audio_inputs.append(("music", idx))
            idx += 1
        audio_pos = len(cmd)  # व्हूश (ट्रांज़िशन के बाद पता चलते हैं) यहीं जुड़ेंगे

        video_len = sum(durs) - (n - 1) * FADE
        last, off = "v0", 0.0
        trans, whoosh_at = FX.transitions(n, lvl, sd), []
        for i in range(1, n):
            off += durs[i - 1] - FADE
            fc.append(f"[{last}][v{i}]xfade=transition={trans[i - 1]}:duration={FADE}:offset={off:.3f}[x{i}]")
            if trans[i - 1] != "fade":
                whoosh_at.append(off - 0.04)
            last = f"x{i}"
        if use_caps:  # बोले जा रहे शब्द, आवाज़ के साथ (आवाज़ 0.5 सेकंड बाद शुरू होती है)
            end_at = video_len - durs[-1] + FADE  # आख़िरी ("फ़ॉलो करें") स्लाइड पर सबटाइटल नहीं
            chunks = [(a_, min(b_, end_at - 0.05), c_) for a_, b_, c_ in ST.caption_chunks(paras, audio_len, 0.5) if a_ < end_at - 0.3]
            lst = ST.caption_track(chunks, font, tmp, video_len, highlight=lvl != "off")
            if lst:
                cmd += ["-f", "concat", "-safe", "0", "-i", lst]
                fc.append(f"[{idx}:v]fps={FPS},format=rgba,trim=duration={video_len:.3f}[cap]")
                fc.append(f"[{last}][cap]overlay=0:{sl.cap_y - 130}:eof_action=pass[vc]")
                idx += 1
                last = "vc"
        if style == "breaking":  # टिकर-पट्टी (चलती) और "ब्रेकिंग" का टिमटिमाता निशान
            tk = os.path.join(tmp, "ticker.png")
            items = [brand.get("name", ""), job.get("tag", ""), brand.get("site", ""), "सच के साथ, सबसे पहले",
                     "लाइक • शेयर • फ़ॉलो"]
            one = ST.ticker_png(items, font, sl.color, tk)
            cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", tk]
            fc.append(f"[{idx}:v]format=rgba[tk]")
            fc.append(f"[{last}][tk]overlay=x='-mod(t*150\\,{one})':y={sl.ticker_y}:eof_action=pass[vt]")
            idx += 1
            bp = os.path.join(tmp, "blink.png")
            ST.blink_png(bp, (210, 20, 30))
            cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", bp]
            fc.append(f"[{idx}:v]format=rgba[bk]")
            fc.append(f"[vt][bk]overlay=x=62:y=183:enable='lt(mod(t\\,1)\\,0.55)'[vb]")
            idx += 1
            last = "vb"
        if lvl != "off":  # ऊपर पतली प्रगति-पट्टी: कितना बाकी है, दिखता रहे
            pt, pb = os.path.join(tmp, "ptrack.png"), os.path.join(tmp, "pbar.png")
            Image.new("RGBA", (W, 10), (0, 0, 0, 110)).save(pt)
            pbar = Image.new("RGBA", (W, 10), sl.color + (255,))
            ImageDraw.Draw(pbar).rectangle((W - 4, 0, W, 10), fill=(255, 255, 255, 255))
            pbar.save(pb)
            cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", pt]
            cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", pb]
            fc.append(f"[{last}][{idx}:v]overlay=0:0:eof_action=pass[pg1]")
            fc.append(f"[pg1][{idx + 1}:v]overlay=x='-w+w*t/{video_len:.3f}':y=0:eof_action=pass[pg2]")
            idx += 2
            last = "pg2"
        if last != f"x{n - 1}":
            fc.append(f"[{last}]format=yuv420p[vf]")
            last = "vf"
        if bl:  # नीचे की पट्टी — पूरे वीडियो में स्थिर (स्लाइड बदलने पर नहीं हिलती)
            idx, last = overlay_banners(cmd, fc, idx, last, bls, video_len, tmp, BANNER_X, FPS)
        if whoosh_at:
            wav = FX.sfx_track(os.path.join(tmp, "whoosh.wav"), whoosh_at, video_len, sd, 0.09 if audio_path else 0.12)
            cmd[audio_pos:audio_pos] = ["-i", wav]
            # input की गिनती: व्हूश बीच में जुड़ा, इसलिए उसके बाद वाले सारे input एक आगे खिसके
            wi = sum(1 for a_ in cmd[:audio_pos] if a_ == "-i")
            fc = [shift_inputs(f, wi) for f in fc]
            audio_inputs.append(("sfx", wi))
            idx += 1
        if audio_inputs:
            parts = []
            for kind, ai in audio_inputs:
                if kind == "voice":
                    fc.append(f"[{ai}:a]adelay=500|500,volume=1.0,aresample=44100[av]")
                    parts.append("[av]")
                elif kind == "sfx":
                    fc.append(f"[{ai}:a]atrim=0:{video_len:.3f},aresample=44100[ax]")
                    parts.append("[ax]")
                else:
                    level = {"low": 0.6, "medium": 1.0, "high": 1.5}.get(str(brand.get("music_level", "medium")), 1.0)
                    vol = (0.10 if audio_path else 0.5) * level
                    fc.append(f"[{ai}:a]volume={vol},atrim=0:{video_len:.3f},afade=t=out:st={max(0, video_len - 1.5):.3f}:d=1.5,aresample=44100[am]")
                    parts.append("[am]")
            if len(parts) >= 2:
                fc.append(f"{''.join(parts)}amix=inputs={len(parts)}:duration=longest:normalize=0[aout]")
            else:
                fc.append(f"{parts[0]}anull[aout]")
            amap = ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
            amap = ["-map", f"{idx}:a", "-c:a", "aac", "-b:a", "64k"]
            idx += 1
        script = os.path.join(tmp, "graph.txt")
        Path(script).write_text(";\n".join(fc), encoding="utf-8")
        cmd += ["-filter_complex_script", script, "-map", f"[{last}]", *amap,
                "-t", f"{video_len:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
        subprocess.run(cmd, check=True)
    return video_len


def shift_inputs(f: str, at: int) -> str:
    """filter में "[N:v]"/"[N:a]" — N >= at हो तो N+1 (बीच में नया input जुड़ने पर)"""
    import re as _re
    return _re.sub(r"\[(\d+):([av])\]", lambda m: f"[{int(m.group(1)) + (1 if int(m.group(1)) >= at else 0)}:{m.group(2)}]", f)


def has_audio(path: str) -> bool:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", path],
                       capture_output=True, text=True, timeout=60)
    return bool(r.stdout.strip())


def reporter_strip(brand: dict, by: str, path: str) -> None:
    """संवाददाता क्लिप पर नीचे की पट्टी: "ग्राउंड रिपोर्ट | नाम" """
    ensure_fonts()
    im = Image.new("RGBA", (W, 190), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    color = hex_rgb(brand.get("color", ""))
    f1, f2 = font("bold", 46), font("semi", 40)
    t1 = "ग्राउंड रिपोर्ट"
    w1 = int(f1.getlength(t1)) + 56
    d.rounded_rectangle((40, 20, 40 + w1, 96), 14, fill=color + (255,))
    d.text((68, 26), t1, font=f1, fill=(255, 255, 255, 255))
    if by.strip():
        w2 = min(W - 80, int(f2.getlength(by)) + 56)
        d.rounded_rectangle((40, 104, 40 + w2, 172), 14, fill=(255, 255, 255, 235))
        d.text((68, 110), by, font=f2, fill=(20, 20, 20, 255))
    im.save(path)


def prepend_intro(intro_path: str, main_path: str, out_path: str, brand: dict, by: str = "", max_sec: float = 20.0,
                  crf: int = 23) -> float:
    """संवाददाता की अपनी क्लिप (अपनी आवाज़ के साथ) Short की शुरुआत में: खड़ी हो तो पूरी स्क्रीन,
    आड़ी हो तो बीच में और पीछे धुंधली; नीचे नाम की पट्टी (पहले 4 सेकंड)"""
    ilen = min(max_sec, probe_duration(intro_path) or max_sec)
    with tempfile.TemporaryDirectory() as tmp:
        strip = os.path.join(tmp, "strip.png")
        reporter_strip(brand, by, strip)
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", intro_path, "-i", main_path, "-loop", "1", "-t", f"{ilen:.3f}", "-i", strip]
        ia = "[0:a]"
        if not has_audio(intro_path):
            cmd += ["-f", "lavfi", "-t", f"{ilen:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
            ia = "[3:a]"
        fc = [
            f"[0:v]trim=0:{ilen:.3f},setpts=PTS-STARTPTS,fps={FPS},split[a][b]",
            f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=24:2[bg]",
            f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg]",
            "[bg][fg]overlay=(W-w)/2:(H-h)/2[iv0]",
            f"[2:v]format=rgba,fade=t=in:st=0.3:d=0.4:alpha=1,fade=t=out:st={min(4.0, ilen - 0.5):.2f}:d=0.4:alpha=1[st]",
            "[iv0][st]overlay=0:H-h-300:shortest=1,setsar=1,format=yuv420p[iv]",
            f"{ia}atrim=0:{ilen:.3f},asetpts=PTS-STARTPTS,aresample=44100,aformat=channel_layouts=stereo,afade=t=out:st={max(0, ilen - 0.3):.2f}:d=0.3[ia]",
            f"[1:v]fps={FPS},scale={W}:{H},setsar=1,format=yuv420p[mv]",
            "[1:a]aresample=44100,aformat=channel_layouts=stereo[ma]",
            "[iv][ia][mv][ma]concat=n=2:v=1:a=1[v][au]",
        ]
        script = os.path.join(tmp, "g.txt")
        Path(script).write_text(";\n".join(fc), encoding="utf-8")
        subprocess.run(cmd + ["-filter_complex_script", script, "-map", "[v]", "-map", "[au]", "-r", str(FPS),
                              "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p",
                              "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", out_path], check=True, timeout=600)
    return ilen + (probe_duration(main_path) or 0)


if __name__ == "__main__":
    import sys

    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    secs = render(data["job"], data["brand"], sys.argv[2], data.get("photo"), data.get("audio"), data.get("music"),
                  media=data.get("media"))
    print(f"ok {secs:.1f}s")
