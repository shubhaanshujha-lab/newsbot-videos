"""
लॉन्ग वीडियो
  render_bulletin(): नया 16:9 (1920x1080) बुलेटिन — इंट्रो, हर ख़बर (बाईं ओर चलती फ़ोटो/क्लिप,
                     दाईं ओर शीर्षक और मुख्य बातें जो एक-एक कर उभरती हैं), आउट्रो; एक आवाज़ + धीमा संगीत
  render_join():     बने हुए 9:16 शॉर्ट वीडियो क्रम से जोड़कर (शुरू में शीर्षक-कार्ड, अंत में आउट्रो-कार्ड)
दोनों YouTube के लिए अध्याय (chapters) भी लौटाते हैं।

अकेले चलाकर जाँच:  python render_long.py sample_long.json out.mp4
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from render import (FPS, LABEL_H, MOTIONS, banner_layer, cover, ensure_fonts, fit_text, font, hex_rgb, overlay_banner,
                    probe_duration, video_still, wrap)

LW, LH = 1920, 1080
CW, CH, CX, CY = 1120, 630, 64, 240          # ख़बर की फ़ोटो/क्लिप का कार्ड
PX = CX + CW + 56                             # दायाँ पैनल
PW = LW - PX - 64
SUB_FADE = 0.45                               # एक ख़बर के भीतर फ़ोटो बदलने का fade
SEG_FADE = 0.7                                # ख़बरों के बीच का बदलाव
FF = ["ffmpeg", "-y", "-loglevel", "error"]
# विज्ञापन/सूचना-पट्टी (डैशबोर्ड/Telegram "बैनर"): नीचे पूरी चौड़ाई में, फ़ोटो-कार्ड (y 870 तक) के नीचे; तब वेबसाइट वाली पट्टी नहीं
LBN_W, LBN_MIN_H, LBN_MAX_H, LBN_BOTTOM = LW - 128, 100, 180, LH - 20


def tc(sec: float) -> str:
    s = int(sec)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


class Look:
    """चैनल की पहचान: ऊपर की पट्टी (लोगो, नाम, तारीख़), नीचे की पट्टी (वेबसाइट)"""

    def __init__(self, brand: dict, date: str):
        self.brand, self.date = brand, date
        self.text_bottom = LH - 96  # पाठ यहाँ तक; पट्टी हो तो उसके ऊपर तक
        self.has_banner = False
        self.color = hex_rgb(brand.get("color", ""))
        self.logo = None
        if brand.get("logo_img") is not None:
            lg = brand["logo_img"].convert("RGBA")
            lg.thumbnail((200, 84))
            self.logo = lg

    def background(self, still: Image.Image | None, card: bool) -> Image.Image:
        if still is not None:
            bg = cover(still.convert("RGB"), LW, LH, smart=False).filter(ImageFilter.GaussianBlur(30))
            bg = Image.blend(bg, Image.new("RGB", (LW, LH), (8, 10, 16)), 0.66).convert("RGBA")
        else:
            bg = Image.new("RGB", (LW, LH), (14, 17, 26))
            d = ImageDraw.Draw(bg)
            for x in range(0, LW, 4):
                k = x / LW
                d.rectangle((x, 0, x + 4, LH), fill=tuple(int(c * (0.32 - 0.22 * k)) + 12 for c in self.color))
            bg = bg.convert("RGBA")
        if card:
            sh = Image.new("RGBA", (CW + 48, CH + 48), (0, 0, 0, 0))
            ImageDraw.Draw(sh).rounded_rectangle((24, 30, sh.width - 24, sh.height - 14), 28, fill=(0, 0, 0, 160))
            bg.alpha_composite(sh.filter(ImageFilter.GaussianBlur(16)), (CX - 24, CY - 24))
        return bg.convert("RGB")

    def frame(self) -> tuple[Image.Image, ImageDraw.ImageDraw]:
        im = Image.new("RGBA", (LW, LH), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rectangle((0, 0, LW, 110), fill=(10, 12, 18, 215))
        x = 64
        if self.logo:
            im.alpha_composite(self.logo, (64, 55 - self.logo.height // 2))
            x = 64 + self.logo.width + 20
        d.text((x, 56), self.brand.get("name", ""), font=font("bold", 46), fill="white", anchor="lm")
        d.text((LW - 64, 56), self.date, font=font("reg", 34), fill=(225, 228, 235), anchor="rm")
        d.rectangle((0, 110, LW, 116), fill=self.color)
        site = self.brand.get("site", "")
        if self.has_banner:  # नीचे विज्ञापन-पट्टी आएगी
            return im, d
        d.rectangle((0, LH - 70, LW, LH), fill=(10, 12, 18, 225))
        d.rectangle((0, LH - 70, 300, LH), fill=self.color)
        d.text((150, LH - 35), "ताज़ा ख़बरें", font=font("bold", 34), fill="white", anchor="mm")
        if site:
            d.text((330, LH - 35), f"पूरी ख़बरें पढ़ें: {site}", font=font("semi", 32), fill="white", anchor="lm")
        return im, d


def story_overlay(look: Look, st: dict, n: int, of: int, upto: int, wide: bool = False) -> Image.Image:
    """wide = फ़ोटो नहीं, तो पूरी चौड़ाई में बड़ा पाठ"""
    im, d = look.frame()
    PX, PW = (160, LW - 320) if wide else (globals()['PX'], globals()['PW'])
    y = 330 if wide else CY
    badge = f"{st.get('badge_label') or 'ख़बर'} {n}/{of}"  # "विस्तार से" वीडियो में "भाग 1/4"
    bf = font("bold", 32)
    bw = int(bf.getlength(badge))
    d.rounded_rectangle((PX, y, PX + bw + 40, y + 56), 28, fill=look.color)
    d.text((PX + 20, y + 28), badge, font=bf, fill="white", anchor="lm")
    tag = (st.get("tag") or "").strip()
    if tag:
        tf = font("semi", 30)
        tx = PX + bw + 56
        tw = int(tf.getlength(tag))
        if tx + tw + 36 < LW - 40:
            d.rounded_rectangle((tx, y, tx + tw + 36, y + 56), 28, outline=(255, 255, 255, 200), width=2)
            d.text((tx + 18, y + 28), tag, font=tf, fill="white", anchor="lm")
    y += 84
    f, lines = fit_text(st.get("headline", ""), "bold", 76 if wide else 56, 38, PW, 3 if wide else 4)
    for ln in lines:
        d.text((PX, y), ln, font=f, fill="white", stroke_width=2, stroke_fill=(0, 0, 0))
        y += int(f.size * 1.3)
    y += 22
    pf = font("semi", 42 if wide else 33)
    lh = 58 if wide else 46
    for p in (st.get("points") or [])[:upto]:
        pl = wrap(p, pf, PW - 44, 3)
        box_h = len(pl) * lh + 26
        if y + box_h > look.text_bottom:
            break
        card = Image.new("RGBA", (PW, box_h), (0, 0, 0, 0))
        ImageDraw.Draw(card).rounded_rectangle((0, 0, PW, box_h), 16, fill=(255, 255, 255, 232))
        im.alpha_composite(card, (PX, y))
        d.rounded_rectangle((PX, y, PX + 10, y + box_h), 5, fill=look.color)
        yy = y + 13
        for ln in pl:
            d.text((PX + 32, yy), ln, font=pf, fill=(22, 26, 34))
            yy += lh
        y += box_h + 16
    return im


def intro_overlay(look: Look, title: str, heads: list[str]) -> Image.Image:
    im, d = look.frame()
    f, lines = fit_text(title, "bold", 64, 44, PW, 3)
    y = CY
    for ln in lines:
        d.text((PX, y), ln, font=f, fill="white", stroke_width=2, stroke_fill=(0, 0, 0))
        y += int(f.size * 1.28)
    d.rectangle((PX, y + 10, PX + 140, y + 16), fill=look.color)
    y += 44
    hf = font("semi", 31)
    for i, h in enumerate(heads[:7], 1):
        hl = wrap(h, hf, PW - 56, 1)
        if y + 52 > look.text_bottom:
            break
        d.rounded_rectangle((PX, y + 4, PX + 40, y + 44), 10, fill=look.color)
        d.text((PX + 20, y + 24), str(i), font=font("bold", 28), fill="white", anchor="mm")
        d.text((PX + 56, y + 2), hl[0] if hl else "", font=hf, fill="white")
        y += 56
    return im


def outro_overlay(look: Look) -> Image.Image:
    im, d = look.frame()
    d.text((LW // 2, 380), "देखने के लिए धन्यवाद", font=font("bold", 92), fill="white", anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0))
    site = look.brand.get("site", "")
    if site:
        sf = font("bold", 56)
        sw = int(sf.getlength(site))
        d.rounded_rectangle((LW // 2 - sw // 2 - 48, 500, LW // 2 + sw // 2 + 48, 610), 55, fill=look.color)
        d.text((LW // 2, 555), site, font=sf, fill="white", anchor="mm")
    d.text((LW // 2, 700), "लाइक • शेयर • सब्सक्राइब", font=font("semi", 50), fill=(230, 232, 238), anchor="mm")
    return im


def load_long_media(items: list[dict], tmp: str, tag: str) -> list[dict]:
    out = []
    for i, m in enumerate(items):
        try:
            if m["type"] == "image":
                img = Image.open(m["path"])
                img.load()
                img = img.convert("RGB")
                if img.width < 300:
                    continue
                src = os.path.join(tmp, f"{tag}c{i}.jpg")
                cover(img, CW * 2, CH * 2).save(src, quality=90)
                out.append({"type": "image", "src": src, "still": img})
            else:
                still = video_still(m["path"], os.path.join(tmp, f"{tag}s{i}.jpg"))
                if still is not None:
                    out.append({"type": "video", "src": m["path"], "still": still})
        except Exception:  # noqa: BLE001
            continue
    return out


def render_segment(subs: list[dict], out: str, tmp: str, mask: str, crf: int) -> float:
    """subs = [{bg, ov, media|None, dur, motion}] → बिना आवाज़ का mp4; अंदर हल्का fade"""
    cmd, fc, idx = list(FF), [], 0
    for i, s in enumerate(subs):
        dur, frames = s["dur"], max(2, int(round(s["dur"] * FPS)))
        cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", s["bg"]]
        ib = idx
        idx += 1
        cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", s["ov"]]
        io = idx
        idx += 1
        fc.append(f"[{io}:v]format=rgba,fade=t=in:st=0:d={0.5 if s.get('fade_text', True) else 0.01}:alpha=1[o{i}]")
        m = s.get("media")
        if m:
            cmd += ["-i", m["src"]]
            ic = idx
            idx += 1
            if m["type"] == "image":
                z, x, y = (e.replace("{F}", str(frames)) for e in MOTIONS[s["motion"] % len(MOTIONS)])
                fc.append(f"[{ic}:v]zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={CW}x{CH}:fps={FPS},format=rgba[c{i}]")
            else:
                fc.append(f"[{ic}:v]scale={CW}:{CH}:force_original_aspect_ratio=increase,crop={CW}:{CH},fps={FPS},"
                          f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration={dur:.3f},"
                          f"trim=duration={dur:.3f},format=rgba[c{i}]")
            cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-framerate", str(FPS), "-i", mask]
            im_ = idx
            idx += 1
            fc.append(f"[c{i}][{im_}:v]alphamerge[ca{i}]")
            fc.append(f"[{ib}:v][ca{i}]overlay={CX}:{CY}:shortest=1[b{i}]")
            fc.append(f"[b{i}][o{i}]overlay=0:0:shortest=1,setsar=1,format=yuv420p[v{i}]")
        else:
            fc.append(f"[{ib}:v][o{i}]overlay=0:0:shortest=1,setsar=1,format=yuv420p[v{i}]")
    last, off = "v0", 0.0
    for i in range(1, len(subs)):
        off += subs[i - 1]["dur"] - SUB_FADE
        fc.append(f"[{last}][v{i}]xfade=transition=fade:duration={SUB_FADE}:offset={off:.3f}[x{i}]")
        last = f"x{i}"
    total = sum(s["dur"] for s in subs) - (len(subs) - 1) * SUB_FADE
    g = os.path.join(tmp, Path(out).stem + ".txt")
    Path(g).write_text(";\n".join(fc), encoding="utf-8")
    cmd += ["-filter_complex_script", g, "-map", f"[{last}]", "-t", f"{total:.3f}", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(max(16, crf - 4)), "-pix_fmt", "yuv420p", out]
    subprocess.run(cmd, check=True)
    return total


def audio_len(path: str | None, text: str, rate: float = 13.0) -> float:
    if path:
        try:
            return probe_duration(path)
        except Exception:  # noqa: BLE001
            pass
    return len(text) / rate  # बिना आवाज़: पढ़ने लायक समय


def render_bulletin(job: dict, brand: dict, out_path: str, music_path: str | None = None, crf: int = 26) -> tuple[float, str]:
    """job: title, date, intro{text,audio_path}, outro{...}, stories[{headline, points, tag, audio_path, media:[{type,path}]}]"""
    ensure_fonts()
    if brand.get("logo_path"):
        try:
            brand = dict(brand, logo_img=Image.open(brand["logo_path"]))
        except Exception:  # noqa: BLE001
            pass
    look = Look(brand, job.get("date", ""))
    stories = job["stories"]
    with tempfile.TemporaryDirectory() as tmp:
        bn = job.get("banner") if isinstance(job.get("banner"), dict) else {}
        bl = None
        if bn.get("kind") and (bn.get("path") or bn.get("kind") == "text"):
            bl = banner_layer(bn, brand, tmp, LBN_W, LBN_MIN_H, LBN_MAX_H, LBN_BOTTOM)
        if bl:
            look.has_banner = True
            look.text_bottom = bl["top"] - (LABEL_H if bl["label"] else 0) - 20
        mask = os.path.join(tmp, "mask.png")
        mk = Image.new("L", (CW, CH), 0)
        ImageDraw.Draw(mk).rounded_rectangle((0, 0, CW, CH), 26, fill=255)
        mk.save(mask)

        segs: list[dict] = []   # {path, dur, audio, label}
        motion = 0
        # ── इंट्रो ──
        first = load_long_media(stories[0].get("media") or [], tmp, "i")[:1]
        it = job.get("intro") or {}
        idur = max(6.0, audio_len(it.get("audio_path"), it.get("text", "")) + 1.2)
        bg = os.path.join(tmp, "bg_i.png")
        look.background(first[0]["still"] if first else None, bool(first)).save(bg)
        ov = os.path.join(tmp, "ov_i.png")
        intro_overlay(look, job.get("title", ""), [s.get("headline", "") for s in stories]).save(ov)
        p = os.path.join(tmp, "seg_i.mp4")
        segs.append({"path": p, "dur": render_segment([{"bg": bg, "ov": ov, "media": first[0] if first else None, "dur": idur, "motion": 0}], p, tmp, mask, crf),
                     "audio": it.get("audio_path"), "label": "परिचय"})
        # ── हर ख़बर ──
        for n, st in enumerate(stories, 1):
            mm = load_long_media(st.get("media") or [], tmp, f"s{n}_")
            dur = max(11.0, audio_len(st.get("audio_path"), st.get("narration", "") or st.get("headline", "")) + 1.4)
            # हर ~7-9 सेकंड पर फ़ोटो/हरकत बदले (एक ही फ़ोटो हो तो भी अलग हरकत), अधिकतम 4 हिस्से
            k = max(1, min(4, max(len(mm), math.ceil(dur / 9)))) if mm else 1
            pts = len(st.get("points") or [])
            subs = []
            each = (dur + (k - 1) * SUB_FADE) / k
            for j in range(k):
                m = mm[j % len(mm)] if mm else None
                bgp = os.path.join(tmp, f"bg_{n}_{j}.png")
                look.background(m["still"] if m else None, bool(m)).save(bgp)
                ovp = os.path.join(tmp, f"ov_{n}_{j}.png")
                upto = pts if k == 1 else max(1, math.ceil((j + 1) * pts / k))
                story_overlay(look, st, n, len(stories), upto, wide=not mm).save(ovp)
                subs.append({"bg": bgp, "ov": ovp, "media": m, "dur": each, "motion": motion, "fade_text": j == 0})
                motion += 1
            p = os.path.join(tmp, f"seg_{n}.mp4")
            segs.append({"path": p, "dur": render_segment(subs, p, tmp, mask, crf), "audio": st.get("audio_path"),
                         "label": f"{n}. {st.get('headline', '')}"[:90]})
        # ── आउट्रो ──
        ot = job.get("outro") or {}
        odur = max(5.0, audio_len(ot.get("audio_path"), ot.get("text", "")) + 1.0)
        bg = os.path.join(tmp, "bg_o.png")
        look.background(None, False).save(bg)
        ov = os.path.join(tmp, "ov_o.png")
        outro_overlay(look).save(ov)
        p = os.path.join(tmp, "seg_o.mp4")
        segs.append({"path": p, "dur": render_segment([{"bg": bg, "ov": ov, "media": None, "dur": odur, "motion": 0}], p, tmp, mask, crf),
                     "audio": ot.get("audio_path"), "label": "समापन"})

        total, chapters = join_segments(segs, out_path, music_path, brand, crf, SEG_FADE, "slideleft", (LW, LH), tmp,
                                        own_audio=False, banner=bl)
        return total, chapters


def join_segments(segs: list[dict], out_path: str, music_path: str | None, brand: dict, crf: int, fade: float,
                  transition: str, size: tuple[int, int], tmp: str, own_audio: bool, banner: dict | None = None) -> tuple[float, str]:
    """हिस्सों को xfade से जोड़ें। own_audio=True: हर हिस्से की अपनी आवाज़ (शॉर्ट्स); False: अलग mp3 फ़ाइलें
    banner = render.banner_layer() की पट्टी — पूरे वीडियो पर नीचे स्थिर"""
    w, h = size
    cmd, fc, idx = list(FF), [], 0
    starts, off = [], 0.0
    for i, s in enumerate(segs):
        starts.append(off)
        off += s["dur"] - fade
    total = sum(s["dur"] for s in segs) - (len(segs) - 1) * fade
    for i, s in enumerate(segs):
        cmd += ["-i", s["path"]]
        fc.append(f"[{idx}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,"
                  f"fps={FPS},setsar=1,format=yuv420p,trim=duration={s['dur']:.3f},setpts=PTS-STARTPTS[s{i}]")
        s["_in"] = idx
        idx += 1
    last = "s0"
    for i in range(1, len(segs)):
        fc.append(f"[{last}][s{i}]xfade=transition={transition}:duration={fade}:offset={starts[i]:.3f}[j{i}]")
        last = f"j{i}"
    if banner:
        idx, last = overlay_banner(cmd, fc, idx, last, banner, total, tmp, (w - banner["w"]) // 2, FPS)
    parts = []
    for i, s in enumerate(segs):
        if own_audio:
            if s.get("has_audio"):
                fc.append(f"[{s['_in']}:a]aresample=44100,aformat=channel_layouts=stereo,atrim=0:{s['dur']:.3f},"
                          f"afade=t=out:st={max(0, s['dur'] - fade):.3f}:d={fade},adelay={int(starts[i] * 1000)}|{int(starts[i] * 1000)}[a{i}]")
                parts.append(f"[a{i}]")
        elif s.get("audio"):
            cmd += ["-i", s["audio"]]
            d = int((starts[i] + (0.6 if i else 0.5)) * 1000)
            fc.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={d}|{d}[a{i}]")
            parts.append(f"[a{i}]")
            idx += 1
    if music_path and os.path.exists(music_path) and not own_audio:
        cmd += ["-stream_loop", "-1", "-i", music_path]
        level = {"low": 0.6, "medium": 1.0, "high": 1.5}.get(str(brand.get("music_level", "medium")), 1.0)
        vol = (0.08 if parts else 0.45) * level
        fc.append(f"[{idx}:a]aresample=44100,aformat=channel_layouts=stereo,volume={vol},atrim=0:{total:.3f},"
                  f"afade=t=in:d=1.5,afade=t=out:st={max(0, total - 2.5):.3f}:d=2.5[am]")
        parts.append("[am]")
        idx += 1
    if parts:
        fc.append(f"{''.join(parts)}amix=inputs={len(parts)}:duration=longest:normalize=0,atrim=0:{total:.3f}[aout]" if len(parts) > 1
                  else f"{parts[0]}atrim=0:{total:.3f}[aout]")
        amap = ["-map", "[aout]", "-c:a", "aac", "-b:a", "128k"]
    else:
        cmd += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
        amap = ["-map", f"{idx}:a", "-c:a", "aac", "-b:a", "64k"]
    g = os.path.join(tmp, "final.txt")
    Path(g).write_text(";\n".join(fc), encoding="utf-8")
    cmd += ["-filter_complex_script", g, "-map", f"[{last}]", *amap, "-t", f"{total:.3f}", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-maxrate", "4M", "-bufsize", "8M",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
    subprocess.run(cmd, check=True)
    return total, chapters_text(starts, segs, total)


def chapters_text(starts: list[float], segs: list[dict], total: float) -> str:
    """YouTube अध्याय: पहला 0:00 पर, हर अध्याय कम से कम 10 सेकंड (छोटे वाले अगले में मिलते हैं)"""
    ch = [[starts[i], s["label"]] for i, s in enumerate(segs) if s.get("label")]
    out: list[list] = []
    for k, (st, lb) in enumerate(ch):
        end = ch[k + 1][0] if k + 1 < len(ch) else total
        if end - st < 10 and (out or k + 1 < len(ch)):
            if not out:      # शुरू का छोटा हिस्सा (परिचय) अगले अध्याय में
                ch[k + 1][0] = st
            continue         # बाकी छोटे हिस्से (समापन) पिछले अध्याय में
        out.append([st, lb])
    if out:
        out[0][0] = 0
    return "\n".join(f"{tc(st)} {lb}" for st, lb in out) if len(out) >= 3 else ""


def card_9x16(look: Look, title: str, sub: str, path: str, end: bool = False) -> None:
    """शॉर्ट्स जोड़ने वाले वीडियो का शीर्षक/आउट्रो कार्ड (1080x1920)"""
    W, H = 1080, 1920
    im = Image.new("RGB", (W, H), (14, 17, 26))
    d = ImageDraw.Draw(im)
    for y in range(0, H, 4):
        k = y / H
        d.rectangle((0, y, W, y + 4), fill=tuple(int(c * (0.4 - 0.3 * k)) + 12 for c in look.color))
    im = im.convert("RGBA")
    d = ImageDraw.Draw(im)
    y = 260
    if look.logo:
        lg = look.logo.copy()
        lg.thumbnail((300, 130))
        im.alpha_composite(lg, (W // 2 - lg.width // 2, y))
        y += lg.height + 30
    d.text((W // 2, y + 30), look.brand.get("name", ""), font=font("bold", 56), fill="white", anchor="mm")
    d.rectangle((W // 2 - 90, y + 90, W // 2 + 90, y + 98), fill=look.color)
    if end:
        d.text((W // 2, 900), "देखने के लिए धन्यवाद", font=font("bold", 78), fill="white", anchor="mm")
        site = look.brand.get("site", "")
        if site:
            sf = font("bold", 50)
            sw = int(sf.getlength(site))
            d.rounded_rectangle((W // 2 - sw // 2 - 40, 1010, W // 2 + sw // 2 + 40, 1110), 50, fill=look.color)
            d.text((W // 2, 1060), site, font=sf, fill="white", anchor="mm")
        d.text((W // 2, 1220), "लाइक • शेयर • सब्सक्राइब", font=font("semi", 44), fill=(230, 232, 238), anchor="mm")
    else:
        f, lines = fit_text(title, "bold", 96, 60, W - 140, 5)
        yy = 960 - len(lines) * int(f.size * 1.3) // 2
        for ln in lines:
            d.text((W // 2, yy), ln, font=f, fill="white", anchor="ma", stroke_width=2, stroke_fill=(0, 0, 0))
            yy += int(f.size * 1.3)
        d.text((W // 2, yy + 60), sub, font=font("reg", 44), fill=(225, 228, 235), anchor="ma")
    im.convert("RGB").save(path)


def render_join(job: dict, brand: dict, out_path: str, clip_paths: list[tuple[str, str]], crf: int = 24) -> tuple[float, str]:
    """clip_paths = [(mp4, शीर्षक)] — बने शॉर्ट्स क्रम से"""
    ensure_fonts()
    if brand.get("logo_path"):
        try:
            brand = dict(brand, logo_img=Image.open(brand["logo_path"]))
        except Exception:  # noqa: BLE001
            pass
    look = Look(brand, job.get("date", ""))
    with tempfile.TemporaryDirectory() as tmp:
        segs = []
        for tag, end in (("start", False), ("end", True)):
            png = os.path.join(tmp, f"{tag}.png")
            card_9x16(look, job.get("title", ""), job.get("date", ""), png, end)
            mp4 = os.path.join(tmp, f"{tag}.mp4")
            subprocess.run(FF + ["-loop", "1", "-t", "3", "-framerate", str(FPS), "-i", png, "-c:v", "libx264", "-preset", "veryfast",
                                 "-crf", "20", "-pix_fmt", "yuv420p", mp4], check=True)
            segs.append({"path": mp4, "dur": 3.0, "has_audio": False, "label": "परिचय" if not end else ""})
        end_seg = segs.pop()
        for n, (p, title) in enumerate(clip_paths, 1):
            try:
                dur = probe_duration(p)
            except Exception:  # noqa: BLE001
                continue
            has_a = bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", p],
                                        capture_output=True, text=True).stdout.strip())
            segs.append({"path": p, "dur": dur, "has_audio": has_a, "label": f"{n}. {title}"[:90]})
        if len(segs) < 3:
            raise RuntimeError("जोड़ने लायक शॉर्ट वीडियो कम हैं")
        segs.append(end_seg)
        return join_segments(segs, out_path, None, brand, crf, 0.5, "fade", (1080, 1920), tmp, own_audio=True)


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    if data["job"].get("mode") == "join":
        secs, ch = render_join(data["job"], data["brand"], sys.argv[2], [tuple(x) for x in data["clips"]])
    else:
        secs, ch = render_bulletin(data["job"], data["brand"], sys.argv[2], data.get("music"))
    print(f"{secs:.1f} सेकंड\n{ch}")


def make_thumbnail(brand: dict, text: str, photo: str | None, date: str, out_path: str) -> None:
    """YouTube थंबनेल 1280×720: पूरी फ़ोटो, नीचे गहरा परदा, बड़े हिंदी अक्षर (2-5 शब्द), चैनल-रंग की पट्टी और लोगो"""
    ensure_fonts()
    if brand.get("logo_img") is None and brand.get("logo_path"):
        try:
            brand = dict(brand, logo_img=Image.open(brand["logo_path"]))
        except Exception:  # noqa: BLE001
            pass
    TW, TH = 1280, 720
    color = hex_rgb(brand.get("color", ""))
    if photo:
        try:
            bg = cover(Image.open(photo).convert("RGB"), TW, TH)
        except Exception:  # noqa: BLE001
            bg = Image.new("RGB", (TW, TH), (20, 24, 34))
    else:
        bg = Image.new("RGB", (TW, TH), (20, 24, 34))
    im = bg.convert("RGBA")
    shade = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    for y in range(TH // 3, TH):  # नीचे की ओर गहरा
        a = int(235 * ((y - TH / 3) / (TH * 2 / 3)) ** 1.1)
        sd.line((0, y, TW, y), fill=(0, 0, 0, a))
    im.alpha_composite(shade)
    d = ImageDraw.Draw(im)
    text = (text or "").strip()
    size = 118
    while size > 64:
        f = font("bold", size)
        lines = wrap(text, f, TW - 120, 2)
        if len(lines) <= 2 and all(f.getlength(l) <= TW - 120 for l in lines):
            break
        size -= 6
    f = font("bold", size)
    lines = wrap(text, f, TW - 120, 2)
    y = TH - 70 - len(lines) * int(size * 1.22)
    for i, ln in enumerate(lines):
        fill = (255, 214, 0, 255) if i == 0 else (255, 255, 255, 255)  # पहली पंक्ति पीली — दूर से दिखे
        d.text((62, y + 4), ln, font=f, fill=(0, 0, 0, 200))
        d.text((58, y), ln, font=f, fill=fill)
        y += int(size * 1.22)
    d.rectangle((0, 0, TW, 14), fill=color + (255,))
    tag = brand.get("name", "")
    if brand.get("logo_img") is not None:
        lg = brand["logo_img"].convert("RGBA")
        lg.thumbnail((240, 110))
        pad = Image.new("RGBA", (lg.width + 28, lg.height + 20), (255, 255, 255, 235))
        pad.alpha_composite(lg, (14, 10))
        im.alpha_composite(pad, (30, 34))
    elif tag:
        ft = font("bold", 40)
        d.rounded_rectangle((30, 34, 30 + int(ft.getlength(tag)) + 40, 100), 12, fill=color + (255,))
        d.text((50, 40), tag, font=ft, fill=(255, 255, 255, 255))
    if date:
        fd = font("semi", 34)
        wdt = int(fd.getlength(date)) + 36
        d.rounded_rectangle((TW - wdt - 30, 34, TW - 30, 90), 12, fill=(0, 0, 0, 170))
        d.text((TW - wdt - 12, 40), date, font=fd, fill=(255, 255, 255, 255))
    im.convert("RGB").save(out_path, "JPEG", quality=90)
