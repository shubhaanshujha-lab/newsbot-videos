"""
NewsBot वीडियो रेंडरर — 1080x1920 (YouTube Shorts / Instagram Reels / WhatsApp Status)

स्लाइड: शुरुआती शीर्षक → 3-5 पंक्तियाँ → "पूरी ख़बर पढ़ें"
पीछे धुंधली फ़ोटो, ऊपर चलती (Ken Burns) फ़ोटो या वीडियो-क्लिप — हर स्लाइड पर अलग; टेक्स्ट हल्के से उभरता है; स्लाइडों के बीच fade।
आवाज़ (narration) हो तो वीडियो उसकी लंबाई के अनुसार; संगीत assets/music.mp3 हो तो धीमा पीछे।
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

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

# नीचे की पट्टी (बैनर): डैशबोर्ड/Telegram से चुनी फ़ोटो, वीडियो या टेक्स्ट — पूरे Short में एक जगह।
# इसके नीचे (~320px) YouTube/Instagram अपना शीर्षक-कैप्शन दिखाते हैं, इसलिए पट्टी उससे ऊपर।
BANNER_X, BANNER_W = 48, W - 96
BANNER_BOTTOM = 1600
BANNER_MIN_H, BANNER_MAX_H = 150, 300
LABEL_H = 44  # "विज्ञापन" की छोटी पट्टी (पैनल के ठीक ऊपर)
TEXT_LIMIT = 1800  # बैनर न हो तो टेक्स्ट यहाँ तक जा सकता है

# Ken Burns: हर स्लाइड पर अलग हरकत (ज़ूम-इन, ज़ूम-आउट, बाएँ-दाएँ पैन, कोने की ओर ज़ूम)
MOTIONS = [
    ("1+0.18*on/{F}", "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"),          # धीरे ज़ूम-इन
    ("1.18-0.18*on/{F}", "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"),       # ज़ूम-आउट
    ("1.15", "(iw-iw/zoom)*on/{F}", "(ih-ih/zoom)/2"),              # बाएँ से दाएँ
    ("1+0.16*on/{F}", "(iw-iw/zoom)*0.2", "(ih-ih/zoom)*0.3"),      # ऊपर-बाएँ की ओर ज़ूम
    ("1.15", "(iw-iw/zoom)*(1-on/{F})", "(ih-ih/zoom)/2"),          # दाएँ से बाएँ
    ("1+0.16*on/{F}", "(iw-iw/zoom)*0.8", "(ih-ih/zoom)*0.7"),      # नीचे-दाएँ की ओर ज़ूम
]


class Slides:
    """हर स्लाइड तीन परतों में: पृष्ठभूमि (धुंधली फ़ोटो) + चलती फ़ोटो/क्लिप (ffmpeg) + टेक्स्ट (पारदर्शी PNG)"""

    def __init__(self, brand: dict, has_card: bool, date: str, tag: str, limit: int = TEXT_LIMIT):
        self.limit = limit  # टेक्स्ट इससे नीचे न जाए (बैनर हो तो उसके ऊपर तक)
        self.brand = brand
        self.color = hex_rgb(brand.get("color", ""))
        self.date = date
        self.tag = tag
        self.has_card = has_card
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
        if self.has_card:  # फ़ोटो-कार्ड की छाया
            shadow = Image.new("RGBA", (CARD_W + 40, CARD_H + 40), (0, 0, 0, 0))
            ImageDraw.Draw(shadow).rounded_rectangle((20, 26, shadow.width - 20, shadow.height - 14), 32, fill=(0, 0, 0, 150))
            bg.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)), (CARD_X - 20, CARD_Y - 20))
        return bg.convert("RGB")

    def base(self, idx: int, total: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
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
        im, d = self.base(idx, total)
        y = 840 if self.has_card else 600
        if self.tag:
            tf = font("bold", 40)
            tw = int(tf.getlength(self.tag))
            d.rounded_rectangle((48, y, 48 + tw + 48, y + 70), 35, fill=self.color)
            d.text((72, y + 35), self.tag, font=tf, fill="white", anchor="lm")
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

    def end(self, idx: int, total: int) -> Image.Image:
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


def load_media(items: list[dict], tmp: str) -> list[dict]:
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
                cover(img, CARD_W * 2, CARD_H * 2).save(src, quality=92)
                out.append({"type": "image", "src": src, "still": img})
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


def panel_h(aspect: float) -> int:
    return int(max(BANNER_MIN_H, min(BANNER_MAX_H, BANNER_W / max(aspect, 0.1))))


def label_png(brand: dict, text: str, path: str) -> None:
    """पैनल के ऊपर दाईं ओर छोटी पट्टी — विज्ञापन हो तो "विज्ञापन" (साफ़ पहचान)"""
    im = Image.new("RGBA", (BANNER_W, LABEL_H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = font("semi", 31)
    tw = int(f.getlength(text)) + 34
    d.rounded_rectangle((BANNER_W - tw, 4, BANNER_W, LABEL_H - 2), 10, fill=(255, 255, 255, 230))
    d.text((BANNER_W - tw // 2, LABEL_H // 2 + 1), text, font=f, fill=(40, 40, 40, 255), anchor="mm")
    im.save(path)


def banner_layer(b: dict, brand: dict, tmp: str) -> dict | None:
    """बैनर का पैनल तैयार: {"kind": "png"|"video", "path", "h", "top", "label"} — न बने तो None"""
    kind = b.get("kind")
    color = hex_rgb(b.get("bg") or brand.get("color", ""))
    try:
        if kind == "text":
            text = " ".join(str(b.get("text") or "").split())[:160]
            if not text:
                return None
            fg = hex_rgb(b.get("fg") or "#ffffff")
            f, lines = fit_height(text, "bold", 60, 36, BANNER_W - 80, 3, 210 - 56, 1.3, 0)
            lh = int(f.size * 1.3)
            h = max(BANNER_MIN_H, len(lines) * lh + 56)
            im = Image.new("RGBA", (BANNER_W, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(im)
            d.rounded_rectangle((0, 0, BANNER_W, h), 26, fill=color + (245,))
            d.rounded_rectangle((0, 0, 14, h), 7, fill=(255, 255, 255, 200))
            y = (h - len(lines) * lh) // 2
            for ln in lines:
                d.text((BANNER_W // 2 + 7, y + lh // 2), ln, font=f, fill=fg + (255,), anchor="mm")
                y += lh
            path = os.path.join(tmp, "banner.png")
            im.save(path)
        elif kind == "image":
            src = Image.open(b["path"])
            src.load()
            src = src.convert("RGB")
            h = panel_h(src.width / src.height)
            if abs((src.width / src.height) / (BANNER_W / h) - 1) <= 0.12:
                pic = cover(src, BANNER_W, h, smart=False)
            else:  # अनुपात अलग — पूरी फ़ोटो बीच में, पीछे उसी की धुंधली परत (कुछ न कटे)
                pic = cover(src, BANNER_W, h, smart=False).filter(ImageFilter.GaussianBlur(18))
                pic = Image.blend(pic, Image.new("RGB", pic.size, (10, 12, 18)), 0.35)
                fg = src.copy()
                fg.thumbnail((BANNER_W, h), Image.LANCZOS)
                pic.paste(fg, ((BANNER_W - fg.width) // 2, (h - fg.height) // 2))
            path = os.path.join(tmp, "banner.png")
            rounded(pic, 26).save(path)
        elif kind == "video":
            vw, vh = video_size(b["path"])
            if vw < 32 or vh < 32:
                return None
            h = panel_h(vw / vh)
            path = b["path"]
        else:
            return None
    except Exception:  # noqa: BLE001  (ख़राब फ़ाइल — Short बिना पट्टी के बने)
        return None
    h -= h % 2
    lab = None
    if b.get("label"):
        lab = os.path.join(tmp, "banner_label.png")
        label_png(brand, str(b["label"])[:30], lab)
    return {"kind": "video" if kind == "video" else "png", "path": path, "h": h, "top": BANNER_BOTTOM - h, "label": lab}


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
        media = [{"type": "image", "path": photo_path}]
    lines = [l for l in job.get("lines", []) if l.strip()][:6]
    total = len(lines) + 2
    audio_len = probe_duration(audio_path) if audio_path else None
    durs = durations(job.get("hook", ""), lines, audio_len)

    with tempfile.TemporaryDirectory() as tmp:
        mm = load_media(media or [], tmp)
        bn = job.get("banner") if isinstance(job.get("banner"), dict) else {}  # पट्टी न हो तो null आता है
        bl = banner_layer(bn, brand, tmp) if bn.get("kind") and (bn.get("path") or bn.get("kind") == "text") else None
        limit = bl["top"] - (LABEL_H if bl and bl["label"] else 0) - 26 if bl else TEXT_LIMIT
        sl = Slides(brand, bool(mm), job.get("date", ""), job.get("tag", ""), limit)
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
            ov.save(op)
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
                    z, x, y = (e.replace("{F}", str(frames)) for e in MOTIONS[i % len(MOTIONS)])
                    fc.append(f"[{ic}:v]zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={CARD_W}x{CARD_H}:fps={FPS},format=rgba[c{i}]")
                else:
                    cmd += ["-i", m["src"]]
                    ic = idx
                    idx += 1
                    fc.append(f"[{ic}:v]scale={CARD_W}:{CARD_H}:force_original_aspect_ratio=increase,crop={CARD_W}:{CARD_H},"
                              f"fps={FPS},trim=duration={dur:.3f},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={dur:.3f},"
                              f"trim=duration={dur:.3f},format=rgba[c{i}]")
                cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", mask]
                im_ = idx
                idx += 1
                fc.append(f"[c{i}][{im_}:v]alphamerge[ca{i}]")
                fc.append(f"[{ib}:v][ca{i}]overlay={CARD_X}:{CARD_Y}:shortest=1[b{i}]")
                fc.append(f"[b{i}][o{i}]overlay=0:0:shortest=1,setsar=1,format=yuv420p[v{i}]")
            else:
                fc.append(f"[{ib}:v][o{i}]overlay=0:0:shortest=1,setsar=1,format=yuv420p[v{i}]")

        audio_inputs = []
        if audio_path:
            cmd += ["-i", audio_path]
            audio_inputs.append(("voice", idx))
            idx += 1
        if music_path and os.path.exists(music_path):
            cmd += ["-stream_loop", "-1", "-i", music_path]
            audio_inputs.append(("music", idx))
            idx += 1

        video_len = sum(durs) - (n - 1) * FADE
        last, off = "v0", 0.0
        for i in range(1, n):
            off += durs[i - 1] - FADE
            fc.append(f"[{last}][v{i}]xfade=transition=fade:duration={FADE}:offset={off:.3f}[x{i}]")
            last = f"x{i}"
        if bl:  # नीचे की पट्टी — पूरे वीडियो में स्थिर (स्लाइड बदलने पर नहीं हिलती)
            bh, by_ = bl["h"], bl["top"]
            if bl["kind"] == "png":
                cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", bl["path"]]
                fc.append(f"[{idx}:v]format=rgba,fade=t=in:st=0.2:d=0.4:alpha=1[bn]")
                idx += 1
            else:  # वीडियो: बिना आवाज़, बार-बार चले; अनुपात अलग हो तो पीछे धुंधली परत
                cmd += ["-stream_loop", "-1", "-t", f"{video_len:.3f}", "-i", bl["path"]]
                bi = idx
                idx += 1
                bmask = os.path.join(tmp, "bmask.png")
                bm = Image.new("L", (BANNER_W, bh), 0)
                ImageDraw.Draw(bm).rounded_rectangle((0, 0, BANNER_W, bh), 26, fill=255)
                bm.save(bmask)
                cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", bmask]
                bmi = idx
                idx += 1
                fc.append(f"[{bi}:v]fps={FPS},trim=duration={video_len:.3f},setpts=PTS-STARTPTS,setsar=1,split[bv1][bv2]")
                fc.append(f"[bv1]scale={BANNER_W}:{bh}:force_original_aspect_ratio=increase,crop={BANNER_W}:{bh},boxblur=16:2[bvb]")
                fc.append(f"[bv2]scale={BANNER_W}:{bh}:force_original_aspect_ratio=decrease,setsar=1[bvf]")
                fc.append(f"[bvb][bvf]overlay=(W-w)/2:(H-h)/2,format=rgba[bvc]")
                fc.append(f"[bvc][{bmi}:v]alphamerge,fade=t=in:st=0.2:d=0.4:alpha=1[bn]")
            fc.append(f"[{last}][bn]overlay={BANNER_X}:{by_}:eof_action=pass[bo]")
            last = "bo"
            if bl["label"]:
                cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", bl["label"]]
                fc.append(f"[{last}][{idx}:v]overlay={BANNER_X}:{by_ - LABEL_H}:eof_action=pass[bl]")
                idx += 1
                last = "bl"
            fc.append(f"[{last}]format=yuv420p[bfin]")
            last = "bfin"
        if audio_inputs:
            parts = []
            for kind, ai in audio_inputs:
                if kind == "voice":
                    fc.append(f"[{ai}:a]adelay=500|500,volume=1.0,aresample=44100[av]")
                    parts.append("[av]")
                else:
                    level = {"low": 0.6, "medium": 1.0, "high": 1.5}.get(str(brand.get("music_level", "medium")), 1.0)
                    vol = (0.10 if audio_path else 0.5) * level
                    fc.append(f"[{ai}:a]volume={vol},atrim=0:{video_len:.3f},afade=t=out:st={max(0, video_len - 1.5):.3f}:d=1.5,aresample=44100[am]")
                    parts.append("[am]")
            if len(parts) == 2:
                fc.append(f"{parts[0]}{parts[1]}amix=inputs=2:duration=longest:normalize=0[aout]")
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
