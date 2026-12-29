"""
एंकर ढाँचा: स्टूडियो में दूर से दिखती (काल्पनिक) AI एंकर — assets/anchor/*.mp4 का लूप
  पीछे की बड़ी स्क्रीन पर ख़बर की फ़ोटो/क्लिप (बारी-बारी, धीमा ज़ूम), डेस्क पर चैनल का लोगो,
  नीचे शीर्षक-पट्टी (हर बात के साथ बदलती), चलती टिकर, ऊपर प्रगति-पट्टी, कोने में "AI एंकर"।
एंकर दूर है, इसलिए होंठ-आवाज़ मिलाने की ज़रूरत नहीं; आवाज़ वही TTS।
नाप assets/anchor/anchor1.mp4 (768x1344 → 1080x1920) के हिसाब से: स्क्रीन y≈80-860, सिर y≈640, डेस्क का अगला हिस्सा y≈1150-1400।
"""
from __future__ import annotations

import os
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import styles as ST

ROOT = Path(__file__).resolve().parent
ASSET_DIR = ROOT / "assets" / "anchor"
W, H, FPS = 1080, 1920, 30
FADE = 0.4
# स्क्रीन पर फ़ोटो का डिब्बा (एंकर के सिर से ऊपर)
BOX_X, BOX_Y, BOX_W, BOX_H = 90, 104, 900, 506
LOGO_CY, LOGO_MAX_W, LOGO_MAX_H = 1272, 640, 170
LT_Y = 1468          # शीर्षक-पट्टी का ऊपरी किनारा
TICKER_Y = 1772
# विज्ञापन/सूचना-पट्टी (डैशबोर्ड/Telegram "बैनर"): डेस्क पर, शीर्षक-पट्टी के ठीक ऊपर; हो तो डेस्क का लोगो नहीं दिखता
BANNER_BOTTOM = LT_Y - 14
BANNER_MIN_H, BANNER_MAX_H = 130, 240


def clips() -> list[str]:
    return sorted(str(p) for p in ASSET_DIR.glob("*.mp4"))


def available() -> bool:
    return bool(clips())


def _wall_frame(color, path: str) -> None:
    """फ़ोटो के चारों ओर चमकती किनारी"""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.rounded_rectangle((BOX_X - 14, BOX_Y - 14, BOX_X + BOX_W + 14, BOX_Y + BOX_H + 14), 22, outline=(120, 190, 255, 200), width=10)
    glow = glow.filter(ImageFilter.GaussianBlur(10))
    im.alpha_composite(glow)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((BOX_X - 6, BOX_Y - 6, BOX_X + BOX_W + 6, BOX_Y + BOX_H + 6), 16, outline=(255, 255, 255, 235), width=5)
    d.rectangle((BOX_X - 3, BOX_Y + BOX_H - 2, BOX_X + BOX_W + 3, BOX_Y + BOX_H + 6), fill=color + (255,))
    im.save(path)


def _mask(path: str) -> None:
    m = Image.new("L", (BOX_W, BOX_H), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, BOX_W, BOX_H), 12, fill=255)
    m.save(path)


def _logo_png(brand: dict, font_fn, path: str) -> None:
    """डेस्क पर चमकता लोगो (लोगो-फ़ाइल हो तो वही, वरना नाम)"""
    im = Image.new("RGBA", (W, 300), (0, 0, 0, 0))
    lg = brand.get("logo_img")
    if lg is not None:
        lg = lg.convert("RGBA")
        lg.thumbnail((LOGO_MAX_W, LOGO_MAX_H))
        x, y = (W - lg.width) // 2, 150 - lg.height // 2
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        sh.paste(Image.new("RGBA", lg.size, (255, 255, 255, 150)), (x, y), lg)
        im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(12)))
        im.alpha_composite(lg, (x, y))
    else:
        name = str(brand.get("name") or "").upper() or "NEWS"
        f = font_fn("bold", 110)
        while f.getlength(name) > LOGO_MAX_W and f.size > 50:
            f = font_fn("bold", f.size - 6)
        g = Image.new("RGBA", im.size, (0, 0, 0, 0))
        ImageDraw.Draw(g).text((W // 2, 150), name, font=f, fill=(140, 200, 255, 255), anchor="mm")
        im.alpha_composite(g.filter(ImageFilter.GaussianBlur(14)))
        ImageDraw.Draw(im).text((W // 2, 150), name, font=f, fill=(255, 255, 255, 245), anchor="mm",
                                stroke_width=3, stroke_fill=(20, 40, 90, 255))
    im.save(path)


def _static_png(brand: dict, job: dict, font_fn, color, path: str, sym: bool) -> None:
    """पूरे वीडियो में स्थिर परत: "AI एंकर", ज़िला, तारीख़"""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = font_fn("semi", 30)
    t = "AI एंकर"
    tw = int(f.getlength(t)) + 34
    d.rounded_rectangle((BOX_X + BOX_W - tw - 14, BOX_Y + BOX_H - 66, BOX_X + BOX_W - 14, BOX_Y + BOX_H - 16), 12, fill=(0, 0, 0, 170))
    d.text((BOX_X + BOX_W - 14 - tw // 2, BOX_Y + BOX_H - 41), t, font=f, fill=(255, 255, 255, 240), anchor="mm")
    if sym:
        t2 = "प्रतीकात्मक चित्र"
        tw2 = int(f.getlength(t2)) + 34
        d.rounded_rectangle((BOX_X + BOX_W - tw2 - 14, BOX_Y + 16, BOX_X + BOX_W - 14, BOX_Y + 66), 12, fill=(0, 0, 0, 170))
        d.text((BOX_X + BOX_W - 14 - tw2 // 2, BOX_Y + 41), t2, font=f, fill=(255, 255, 255, 240), anchor="mm")
    tag = str(job.get("tag") or "")
    if tag:
        tf = font_fn("bold", 34)
        w = int(tf.getlength(tag)) + 74
        d.rounded_rectangle((BOX_X + 16, BOX_Y + 16, BOX_X + 16 + w, BOX_Y + 70), 27, fill=color + (240,))
        r = 9
        cx, cy = BOX_X + 42, BOX_Y + 39
        d.ellipse((cx - r, cy - r - 4, cx + r, cy + r - 4), fill=(255, 255, 255))
        d.polygon([(cx - r + 2, cy + 2), (cx + r - 2, cy + 2), (cx, cy + 16)], fill=(255, 255, 255))
        d.text((BOX_X + 62, BOX_Y + 43), tag, font=tf, fill="white", anchor="lm")
    im.save(path)


def _lower_third(brand: dict, text: str, kicker: str, font_fn, color, path: str) -> None:
    """नीचे की शीर्षक-पट्टी: ऊपर लाल टैब (चैनल · कब), नीचे सफ़ेद पट्टी पर 1-3 पंक्तियाँ"""
    from render import wrap  # एक ही जगह की wrap
    im = Image.new("RGBA", (W, 300), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    kf = font_fn("bold", 34)
    kw = int(kf.getlength(kicker)) + 50
    d.rectangle((40, 0, 40 + kw, 58), fill=color + (255,))
    d.text((40 + kw // 2, 30), kicker, font=kf, fill="white", anchor="mm")
    size = 52
    while True:
        f = font_fn("bold", size)
        lines = wrap(text, f, W - 130, 3)
        if " ".join(lines).replace("…", "").strip() == " ".join(text.split()) or size <= 38:
            break
        size -= 4
    lh = int(size * 1.32)
    box_h = 26 + lh * len(lines)
    d.rectangle((40, 58, W - 40, 58 + box_h), fill=(255, 255, 255, 248))
    d.rectangle((40, 58, 52, 58 + box_h), fill=color + (255,))
    y = 58 + 14
    for ln in lines:
        d.text((76, y + lh // 2), ln, font=f, fill=(15, 15, 25), anchor="lm")
        y += lh
    im.save(path)


def _wall_card(text: str, brand: dict, font_fn, color, path: str) -> None:
    """फ़ोटो न हो तो स्क्रीन पर: गहरा रंग + बड़ा शीर्षक"""
    from render import wrap
    im = Image.new("RGB", (BOX_W * 2, BOX_H * 2), (12, 24, 60))
    d = ImageDraw.Draw(im)
    for y in range(im.height):
        k = y / im.height
        d.line([(0, y), (im.width, y)], fill=(int(12 + 30 * k), int(24 + 20 * k), int(70 + 40 * k)))
    f = font_fn("bold", 96)
    lines = wrap(text, f, im.width - 160, 4)
    y = im.height // 2 - len(lines) * 62
    for ln in lines:
        d.text((im.width // 2, y + 62), ln, font=f, fill="white", anchor="mm")
        y += 124
    d.rectangle((0, im.height - 22, im.width, im.height), fill=color)
    im.save(path, quality=92)


def mix_audio(cmd: list[str], fc: list[str], idx: int, audio_path, music_path, brand: dict, video_len: float) -> list[str]:
    """आवाज़ + धीमा संगीत (न हो तो ख़ामोश पट्टी); लौटाए: ffmpeg के -map वाले तर्क"""
    parts = []
    if audio_path:
        cmd += ["-i", audio_path]
        fc.append(f"[{idx}:a]adelay=500|500,aresample=44100[av]")
        parts.append("[av]")
        idx += 1
    if music_path and os.path.exists(music_path):
        level = {"low": 0.6, "medium": 1.0, "high": 1.5}.get(str(brand.get("music_level", "medium")), 1.0)
        vol = (0.10 if audio_path else 0.5) * level
        cmd += ["-stream_loop", "-1", "-i", music_path]
        fc.append(f"[{idx}:a]volume={vol},atrim=0:{video_len:.3f},afade=t=out:st={max(0, video_len - 1.5):.3f}:d=1.5,aresample=44100[am]")
        parts.append("[am]")
        idx += 1
    if parts:
        fc.append(f"{''.join(parts)}amix=inputs={len(parts)}:duration=longest:normalize=0[aout]" if len(parts) > 1 else f"{parts[0]}anull[aout]")
        return ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"]
    cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    return ["-map", f"{idx}:a", "-c:a", "aac", "-b:a", "64k"]


def render_anchor(job: dict, brand: dict, out_path: str, audio_path: str | None, music_path: str | None,
                  crf: int, mm: list[dict], lines: list[str], durs: list[float], tmp: str, font_fn,
                  bl=None) -> float:
    """mm = load_media() की सूची; durs = [शीर्षक, पंक्तियाँ…, अंत]; bl = render.banner_layer() की पट्टी (न हो तो None)"""
    from render import hex_rgb, overlay_banners, probe_duration  # noqa: F401
    color = hex_rgb(brand.get("color", "#c0392b"))
    hook = str(job.get("hook", ""))
    n = len(durs)
    video_len = sum(durs) - (n - 1) * FADE
    texts = [hook] + lines + ["हर ख़बर, सबसे पहले — फ़ॉलो करें " + str(brand.get("name") or "")]
    kick = [str(brand.get("name") or "समाचार")] + [f"{i + 1}/{len(lines)}" for i in range(len(lines))] + [str(brand.get("site") or "")]
    sym = any(m.get("sym") for m in mm)

    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    fc: list[str] = []
    idx = 0
    # 1. स्टूडियो (एंकर का लूप)
    pool = clips()
    clip = pool[int(job.get("id") or 0) % len(pool)]
    cmd += ["-stream_loop", "-1", "-t", f"{video_len:.3f}", "-i", clip]
    fc.append(f"[{idx}:v]fps={FPS},scale=-2:{H},crop={W}:{H},setsar=1,trim=duration={video_len:.3f},setpts=PTS-STARTPTS,format=yuv420p[studio]")
    idx += 1
    # 2. स्क्रीन पर फ़ोटो/क्लिप — हर स्लाइड पर एक, धीमा ज़ूम, आपस में fade
    mask = os.path.join(tmp, "amask.png")
    _mask(mask)
    seg = []
    r = random.Random(int(job.get("id") or 0))
    for i, dur in enumerate(durs):
        frames = max(2, int(round(dur * FPS)))
        m = mm[(0 if i in (0, n - 1) else i) % len(mm)] if mm else None
        if m and m["type"] == "video":
            cmd += ["-stream_loop", "-1", "-t", f"{dur:.3f}", "-i", m["src"]]
            fc.append(f"[{idx}:v]fps={FPS},scale={BOX_W}:{BOX_H}:force_original_aspect_ratio=increase,crop={BOX_W}:{BOX_H},setsar=1,"
                      f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,format=yuva420p[w{i}]")
        else:
            src = m["src"] if m else os.path.join(tmp, "wallcard.jpg")
            if not m and not os.path.exists(src):
                _wall_card(hook, brand, font_fn, color, src)
            zin = r.random() < 0.6
            z = f"1+0.10*on/{frames}" if zin else f"1.10-0.10*on/{frames}"
            cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", src]
            fc.append(f"[{idx}:v]scale={BOX_W * 2}:{BOX_H * 2}:force_original_aspect_ratio=increase,crop={BOX_W * 2}:{BOX_H * 2},"
                      f"zoompan=z='{z}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={BOX_W}x{BOX_H}:fps={FPS},"
                      f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,setsar=1,format=yuva420p[w{i}]")
        idx += 1
        seg.append(f"w{i}")
    last, off = seg[0], 0.0
    for i in range(1, n):
        off += durs[i - 1] - FADE
        fc.append(f"[{last}][{seg[i]}]xfade=transition=fade:duration={FADE}:offset={off:.3f}[wx{i}]")
        last = f"wx{i}"
    cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", mask]
    fc.append(f"[{last}]format=rgba[wl];[{idx}:v]format=gray[wm];[wl][wm]alphamerge[wall]")
    idx += 1
    fc.append(f"[studio][wall]overlay={BOX_X}:{BOX_Y}:shortest=1[s1]")
    # 3. किनारी, लोगो, स्थिर लेबल
    fr, lp, st = (os.path.join(tmp, x) for x in ("aframe.png", "alogo.png", "astatic.png"))
    _wall_frame(color, fr)
    _logo_png(brand, font_fn, lp)
    _static_png(brand, job, font_fn, color, st, sym)
    last = "s1"
    layers = ((fr, "0:0"), (st, "0:0")) if bl else ((fr, "0:0"), (lp, f"0:{LOGO_CY - 150}"), (st, "0:0"))
    for k, (p, xy) in enumerate(layers):
        cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", p]
        fc.append(f"[{last}][{idx}:v]overlay={xy}:eof_action=pass[sx{k}]")
        last = f"sx{k}"
        idx += 1
    if bl:  # पट्टी (एक हो तो पूरे वीडियो में स्थिर, कई हों तो बारी-बारी)
        idx, last = overlay_banners(cmd, fc, idx, last, bl, video_len, tmp, lambda b: (W - b["w"]) // 2, FPS)
    # 4. शीर्षक-पट्टी — हर स्लाइड पर बदलती (नीचे से उभरे)
    t0 = 0.0
    for i, (txt, k) in enumerate(zip(texts, kick)):
        p = os.path.join(tmp, f"lt{i}.png")
        _lower_third(brand, txt, k, font_fn, color, p)
        a = max(0.0, t0 - (FADE / 2 if i else 0))
        b = t0 + durs[i] - FADE / 2 if i < n - 1 else video_len
        cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", p]
        fc.append(f"[{idx}:v]format=rgba,fade=t=in:st={a + 0.05:.3f}:d=0.3:alpha=1[l{i}]")
        fc.append(f"[{last}][l{i}]overlay=x=0:y='{LT_Y}+max(0\\,40-(t-{a:.3f})*200)':enable='between(t\\,{a:.3f}\\,{b:.3f})'[lo{i}]")
        last = f"lo{i}"
        idx += 1
        t0 += durs[i] - FADE
    # 5. चलती टिकर
    tk = os.path.join(tmp, "aticker.png")
    items = [str(brand.get("name") or ""), str(job.get("tag") or ""), str(job.get("date") or ""), str(brand.get("site") or ""),
             "सच के साथ, सबसे पहले", "लाइक • शेयर • फ़ॉलो"]
    one = ST.ticker_png(items, font_fn, color, tk)
    cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", tk]
    fc.append(f"[{idx}:v]format=rgba[tk]")
    fc.append(f"[{last}][tk]overlay=x='-mod(t*140\\,{one})':y={TICKER_Y}:eof_action=pass[vt]")
    idx += 1
    last = "vt"
    # 6. ऊपर प्रगति-पट्टी
    pb = os.path.join(tmp, "apbar.png")
    Image.new("RGBA", (W, 10), color + (255,)).save(pb)
    cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", pb]
    fc.append(f"[{last}][{idx}:v]overlay=x='-w+w*t/{video_len:.3f}':y=0:eof_action=pass,format=yuv420p[vf]")
    idx += 1
    last = "vf"
    # 7. आवाज़ + धीमा संगीत
    amap = mix_audio(cmd, fc, idx, audio_path, music_path, brand, video_len)
    script = os.path.join(tmp, "agraph.txt")
    Path(script).write_text(";\n".join(fc), encoding="utf-8")
    cmd += ["-filter_complex_script", script, "-map", f"[{last}]", *amap, "-t", f"{video_len:.3f}", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
    subprocess.run(cmd, check=True)
    return video_len
