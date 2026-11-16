"""
NewsBot वीडियो रेंडरर — 1080x1920 (YouTube Shorts / Instagram Reels / WhatsApp Status)

स्लाइड: शुरुआती शीर्षक → 3-5 पंक्तियाँ → "पूरी ख़बर पढ़ें"
पीछे ख़बर की फ़ोटो (धुंधली), ऊपर साफ़ फ़ोटो, स्लाइडों के बीच fade।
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


def cover(img: Image.Image, w: int, h: int) -> Image.Image:
    r = max(w / img.width, h / img.height)
    img = img.resize((max(w, int(img.width * r + 0.5)), max(h, int(img.height * r + 0.5))), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def rounded(img: Image.Image, radius: int) -> Image.Image:
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, img.width, img.height), radius, fill=255)
    out = img.convert("RGBA")
    out.putalpha(mask)
    return out


class Slides:
    def __init__(self, brand: dict, photo: Image.Image | None, date: str, tag: str):
        self.brand = brand
        self.color = hex_rgb(brand.get("color", ""))
        self.date = date
        self.tag = tag
        # पृष्ठभूमि
        if photo:
            bg = cover(photo.convert("RGB"), W, H).filter(ImageFilter.GaussianBlur(28))
            bg = Image.blend(bg, Image.new("RGB", (W, H), (8, 10, 16)), 0.62)
        else:
            bg = Image.new("RGB", (W, H), (14, 17, 26))
            d = ImageDraw.Draw(bg)
            for y in range(H):
                k = y / H
                d.line([(0, y), (W, y)], fill=tuple(int(c * (0.35 - 0.25 * k)) + 10 for c in self.color))
        self.bg = bg
        self.photo = rounded(cover(photo.convert("RGB"), 984, 554), 28) if photo else None
        self.logo = None
        if brand.get("logo_img") is not None:
            lg = brand["logo_img"].convert("RGBA")
            lg.thumbnail((220, 88))
            self.logo = lg

    def base(self, idx: int, total: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        im = self.bg.copy().convert("RGBA")
        d = ImageDraw.Draw(im)
        # ऊपर ब्रांड पट्टी
        x = 48
        if self.logo:
            im.alpha_composite(self.logo, (48, 102 - self.logo.height // 2))
            x = 48 + self.logo.width + 18
        d.text((x, 104), self.brand.get("name", ""), font=font("bold", 50), fill="white", anchor="lm")
        d.text((W - 48, 104), self.date, font=font("reg", 34), fill=(225, 228, 235), anchor="rm")
        d.rectangle((48, 150, W - 48, 156), fill=self.color)
        # फ़ोटो
        if self.photo:
            shadow = Image.new("RGBA", (self.photo.width + 40, self.photo.height + 40), (0, 0, 0, 0))
            ImageDraw.Draw(shadow).rounded_rectangle((20, 26, shadow.width - 20, shadow.height - 14), 32, fill=(0, 0, 0, 150))
            im.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(14)), (28, 196))
            im.alpha_composite(self.photo, (48, 216))
        # नीचे प्रगति-पट्टी
        gap, bw = 10, (W - 96 - 10 * (total - 1)) / total
        for i in range(total):
            x0 = 48 + i * (bw + gap)
            d.rounded_rectangle((x0, H - 92, x0 + bw, H - 82), 5, fill=self.color if i <= idx else (255, 255, 255, 70))
        return im, d

    def hook(self, text: str, idx: int, total: int) -> Image.Image:
        im, d = self.base(idx, total)
        y = 840 if self.photo else 600
        if self.tag:
            tf = font("bold", 40)
            tw = int(tf.getlength(self.tag))
            d.rounded_rectangle((48, y, 48 + tw + 48, y + 70), 35, fill=self.color)
            d.text((72, y + 35), self.tag, font=tf, fill="white", anchor="lm")
            y += 110
        f, lines = fit_text(text, "bold", 92, 60, W - 110, 6)
        lh = int(f.size * 1.32)
        for ln in lines:
            d.text((52, y), ln, font=f, fill="white", stroke_width=2, stroke_fill=(0, 0, 0))
            y += lh
        return im

    def point(self, text: str, n: int, of: int, idx: int, total: int) -> Image.Image:
        im, d = self.base(idx, total)
        f, lines = fit_text(text, "semi", 74, 50, W - 180, 7)
        lh = int(f.size * 1.36)
        box_h = len(lines) * lh + 120
        top = max(820, 1040 - box_h // 2) if self.photo else max(300, 900 - box_h // 2)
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
        d.text((W // 2, 1030), "पूरी ख़बर पढ़ें", font=font("bold", 88), fill="white", anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
        site = self.brand.get("site", "")
        if site:
            sf = font("bold", 52)
            sw = int(sf.getlength(site))
            d.rounded_rectangle((W // 2 - sw // 2 - 40, 1120, W // 2 + sw // 2 + 40, 1216), 48, fill=self.color)
            d.text((W // 2, 1168), site, font=sf, fill="white", anchor="mm")
        d.text((W // 2, 1300), "लाइक • शेयर • फ़ॉलो", font=font("semi", 46), fill=(230, 232, 238), anchor="mm")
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


def render(job: dict, brand: dict, out_path: str, photo_path: str | None, audio_path: str | None,
           music_path: str | None = None, crf: int = 23) -> float:
    ensure_fonts()
    photo = Image.open(photo_path) if photo_path else None
    if brand.get("logo_path"):
        try:
            brand = dict(brand, logo_img=Image.open(brand["logo_path"]))
        except Exception:
            pass
    sl = Slides(brand, photo, job.get("date", ""), job.get("tag", ""))
    lines = [l for l in job.get("lines", []) if l.strip()][:6]
    total = len(lines) + 2
    audio_len = probe_duration(audio_path) if audio_path else None
    durs = durations(job.get("hook", ""), lines, audio_len)

    with tempfile.TemporaryDirectory() as tmp:
        imgs = [sl.hook(job.get("hook", ""), 0, total)]
        imgs += [sl.point(t, i + 1, len(lines), i + 1, total) for i, t in enumerate(lines)]
        imgs.append(sl.end(total - 1, total))
        paths = []
        for i, im in enumerate(imgs):
            p = os.path.join(tmp, f"s{i}.png")
            im.convert("RGB").save(p)
            paths.append(p)

        cmd = ["ffmpeg", "-y", "-loglevel", "error"]
        for p, dur in zip(paths, durs):
            cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", p]
        n = len(paths)
        audio_inputs = []
        if audio_path:
            cmd += ["-i", audio_path]
            audio_inputs.append(("voice", n + len(audio_inputs)))
        if music_path and os.path.exists(music_path):
            cmd += ["-stream_loop", "-1", "-i", music_path]
            audio_inputs.append(("music", n + len(audio_inputs)))

        video_len = sum(durs) - (n - 1) * FADE
        fc = []
        for i, dur in enumerate(durs):
            fc.append(f"[{i}:v]scale={W}:{H},setsar=1,format=yuv420p[v{i}]")
        last, off = "v0", 0.0
        for i in range(1, n):
            off += durs[i - 1] - FADE
            fc.append(f"[{last}][v{i}]xfade=transition=fade:duration={FADE}:offset={off:.3f}[x{i}]")
            last = f"x{i}"
        amap = []
        if audio_inputs:
            parts = []
            for kind, idx in audio_inputs:
                if kind == "voice":
                    fc.append(f"[{idx}:a]adelay=500|500,volume=1.0,aresample=44100[av]")
                    parts.append("[av]")
                else:
                    level = {"low": 0.6, "medium": 1.0, "high": 1.5}.get(str(brand.get("music_level", "medium")), 1.0)
                    vol = (0.10 if audio_path else 0.5) * level
                    fc.append(f"[{idx}:a]volume={vol},atrim=0:{video_len:.3f},afade=t=out:st={max(0, video_len - 1.5):.3f}:d=1.5,aresample=44100[am]")
                    parts.append("[am]")
            if len(parts) == 2:
                fc.append(f"{parts[0]}{parts[1]}amix=inputs=2:duration=longest:normalize=0[aout]")
            else:
                fc.append(f"{parts[0]}anull[aout]")
            amap = ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"]
        else:
            cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
            amap = ["-map", f"{n}:a", "-c:a", "aac", "-b:a", "64k"]
        cmd += ["-filter_complex", ";".join(fc), "-map", f"[{last}]", *amap,
                "-t", f"{video_len:.3f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
        subprocess.run(cmd, check=True)
    return video_len


if __name__ == "__main__":
    import sys

    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    secs = render(data["job"], data["brand"], sys.argv[2], data.get("photo"), data.get("audio"), data.get("music"))
    print(f"ok {secs:.1f}s")
