"""
"एंकर घेरा" ढाँचा: पूरी स्क्रीन पर ख़बर की फ़ोटो/क्लिप (धीमा ज़ूम, आपस में fade), कोने के गोल घेरे में
(काल्पनिक) AI एंकर, ऊपर चैनल-नाम और ज़िला, नीचे शीर्षक-पट्टी और टिकर।
आड़ी फ़ोटो काटी नहीं जाती: पूरी चौड़ाई में दिखती है, पीछे उसी का धुंधला रूप।
फ़ोटो न हो तो ख़बर की पंक्तियों से AI चित्र (Cloudflare) बनते हैं; वे भी न बनें तो शीर्षक-कार्ड।
"""
from __future__ import annotations

import os
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

import anchor as AN
import styles as ST

W, H, FPS, FADE = AN.W, AN.H, AN.FPS, AN.FADE
# एंकर-क्लिप (1080x1920 पर) में चेहरे-कंधों वाला चौकोर हिस्सा
CROP_X, CROP_Y, CROP_S = 340, 615, 400
D = 330               # घेरे का व्यास
CX = 40               # घेरे का बायाँ किनारा
CW, CH = 1620, 2880   # ज़ूम के लिए बड़ा कैनवास


def _canvas(src: str, path: str) -> None:
    im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
    if im.width / im.height <= 0.75:  # खड़ी फ़ोटो: पूरी स्क्रीन
        ImageOps.fit(im, (CW, CH), Image.LANCZOS, centering=(0.5, 0.35)).save(path, quality=93)
        return
    bg = ImageOps.fit(im, (CW // 6, CH // 6)).filter(ImageFilter.GaussianBlur(6)).resize((CW, CH))
    bg = Image.blend(bg, Image.new("RGB", bg.size, (6, 10, 24)), 0.45)
    fw = int(CW * 0.90)   # ज़ूम में किनारे न कटें
    fh = min(int(im.height * fw / im.width), int(CH * 0.56))
    fg = ImageOps.contain(im, (fw, fh), Image.LANCZOS)
    x, y = (CW - fg.width) // 2, int(CH * 0.40) - fg.height // 2
    ImageDraw.Draw(bg).rectangle((x - 6, y - 6, x + fg.width + 5, y + fg.height + 5), fill=(255, 255, 255))
    bg.paste(fg, (x, y))
    bg.save(path, quality=93)


def ai_images(job: dict, lines: list[str], tmp: str) -> list[dict]:
    """बिना फ़ोटो वाली ख़बर: शीर्षक और हर पंक्ति के लिए सपाट-चित्र (असली फ़ोटो जैसा नहीं)"""
    import imgguard
    import scenic
    if not scenic._cf_ok():
        return []
    texts = [str(job.get("hook") or "")] + lines
    base = scenic.PROMPT_SYSTEM
    scenic.PROMPT_SYSTEM = base + "\n" + scenic.NEWS_NOTE
    imgguard.reset()
    try:
        vis = scenic.visual_prompts(texts, texts[0], print)
    finally:
        scenic.PROMPT_SYSTEM = base
    out = []
    for i, t in enumerate(texts[:max(imgguard.per_video(), 5)]):
        p = os.path.join(tmp, f"ai{i}.jpg")
        if scenic.gen_image((vis[i] or {}).get("prompt") or t, "flat", 2000 + i * 37, p, print):
            out.append({"type": "image", "src": p, "ai": True})
    print(imgguard.summary(), flush=True)
    return out


def _shade_png(brand: dict, job: dict, font_fn, color, path: str, label: str) -> None:
    """स्थिर परत: ऊपर-नीचे हल्का अँधेरा, चैनल-नाम/लोगो, ज़िला, तारीख़, "AI चित्र"/"प्रतीकात्मक" निशान"""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for y in range(300):
        d.line([(0, y), (W, y)], fill=(4, 8, 20, int(205 * (1 - y / 300) ** 1.3)))
    for y in range(1050, H):
        d.line([(0, y), (W, y)], fill=(4, 8, 20, int(225 * min(1.0, (y - 1050) / 520))))
    x = 40
    lg = brand.get("logo_img")
    if lg is not None:
        lg = lg.convert("RGBA")
        lg.thumbnail((240, 96))
        im.alpha_composite(lg, (x, 80 - lg.height // 2))
        x += lg.width + 20
    name = str(brand.get("name") or "")
    nf = font_fn("bold", 48)
    while nf.getlength(name) > W - x - 40 and nf.size > 28:
        nf = font_fn("bold", nf.size - 4)
    d.text((x, 80), name, font=nf, fill="white", anchor="lm", stroke_width=2, stroke_fill=(0, 0, 0))
    y = 146
    tag = str(job.get("tag") or "")
    tx = 40
    if tag:
        tf = font_fn("bold", 34)
        tw = int(tf.getlength(tag)) + 44
        d.rounded_rectangle((tx, y, tx + tw, y + 56), 12, fill=color + (245,))
        d.text((tx + tw // 2, y + 30), tag, font=tf, fill="white", anchor="mm")
        tx += tw + 18
    d.text((tx, y + 30), str(job.get("date") or ""), font=font_fn("semi", 32), fill=(240, 242, 248), anchor="lm",
           stroke_width=2, stroke_fill=(0, 0, 0))
    if label:
        lf = font_fn("semi", 28)
        lw = int(lf.getlength(label)) + 32
        d.rounded_rectangle((W - 36 - lw, y + 4, W - 36, y + 52), 12, fill=(0, 0, 0, 170))
        d.text((W - 36 - lw // 2, y + 28), label, font=lf, fill="white", anchor="mm")
    im.save(path)


def _ring_png(color, font_fn, path: str) -> None:
    """घेरे की किनारी (सफ़ेद + चैनल-रंग) और नीचे "AI एंकर"; चारों ओर 30px जगह"""
    s = D + 60
    im = Image.new("RGBA", (s * 3, s * 3), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((60, 60, (s - 20) * 3, (s - 20) * 3), outline=color + (255,), width=30)
    d.ellipse((88, 88, (s - 30) * 3 + 2, (s - 30) * 3 + 2), outline=(255, 255, 255, 255), width=18)
    im = im.resize((s, s), Image.LANCZOS)
    d = ImageDraw.Draw(im)
    f = font_fn("bold", 28)
    tw = int(f.getlength("AI एंकर")) + 34
    d.rounded_rectangle((s // 2 - tw // 2, s - 52, s // 2 + tw // 2, s - 8), 22, fill=color + (255,))
    d.text((s // 2, s - 29), "AI एंकर", font=f, fill="white", anchor="mm")
    im.save(path)


def render_circle(job: dict, brand: dict, out_path: str, audio_path, music_path, crf: int,
                  media: list[dict], lines: list[str], durs: list[float], tmp: str, font_fn, bl=None) -> float:
    from render import hex_rgb, overlay_banners
    color = hex_rgb(brand.get("color", "#c0392b"))
    hook = str(job.get("hook", ""))
    n = len(durs)
    video_len = sum(durs) - (n - 1) * FADE
    texts = [hook] + lines + ["हर ख़बर, सबसे पहले — फ़ॉलो करें " + str(brand.get("name") or "")]
    kick = [str(brand.get("name") or "समाचार")] + [f"{i + 1}/{len(lines)}" for i in range(len(lines))] + [str(brand.get("site") or "")]

    mm = [{"type": m.get("type"), "src": m["path"], "sym": m.get("sym")} for m in media if os.path.exists(str(m.get("path")))]
    if not mm:
        mm = ai_images(job, lines, tmp)
    label = "AI चित्र" if any(m.get("ai") for m in mm) else ("प्रतीकात्मक चित्र" if any(m.get("sym") for m in mm) else "")
    good = []
    for i, m in enumerate(mm):
        if m["type"] != "video":
            p = os.path.join(tmp, f"c{i}.jpg")
            try:
                _canvas(m["src"], p)
            except Exception as e:  # noqa: BLE001
                print(f"फ़ोटो नहीं खुली: {e}", flush=True)
                continue
            m = dict(m, src=p)
        good.append(m)
    mm = good
    if not mm:
        card = os.path.join(tmp, "card.jpg")
        AN._wall_card(hook, brand, font_fn, color, card)
        p = os.path.join(tmp, "card_c.jpg")
        _canvas(card, p)
        mm = [{"type": "image", "src": p}]

    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    fc: list[str] = []
    idx = 0
    # 1. पूरी स्क्रीन पर फ़ोटो/क्लिप
    r = random.Random(int(job.get("id") or 0))
    for i, dur in enumerate(durs):
        frames = max(2, int(round(dur * FPS)))
        m = mm[(0 if i == n - 1 else i) % len(mm)]
        if m["type"] == "video":
            cmd += ["-stream_loop", "-1", "-t", f"{dur:.3f}", "-i", m["src"]]
            fc.append(f"[{idx}:v]fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,"
                      f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,format=yuv420p[w{i}]")
        else:
            z = f"1+0.09*on/{frames}" if (i + int(r.random() * 2)) % 2 == 0 else f"1.09-0.09*on/{frames}"
            cmd += ["-i", m["src"]]
            fc.append(f"[{idx}:v]zoompan=z='{z}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d={frames}:s={W}x{H}:fps={FPS},"
                      f"trim=duration={dur:.3f},setpts=PTS-STARTPTS,setsar=1,format=yuv420p[w{i}]")
        idx += 1
    last, off = "w0", 0.0
    for i in range(1, n):
        off += durs[i - 1] - FADE
        fc.append(f"[{last}][w{i}]xfade=transition={'fade' if i % 2 else 'smoothleft'}:duration={FADE}:offset={off:.3f}[wx{i}]")
        last = f"wx{i}"
    # 2. स्थिर परत
    sp = os.path.join(tmp, "cshade.png")
    _shade_png(brand, job, font_fn, color, sp, label)
    cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", sp]
    fc.append(f"[{last}][{idx}:v]overlay=0:0:eof_action=pass[s1]")
    idx += 1
    last = "s1"
    top = AN.LT_Y
    if bl:  # विज्ञापन-पट्टी हो तो घेरा उसके ऊपर
        top = min(b.get("top", AN.BANNER_BOTTOM - AN.BANNER_MAX_H) - 56 for b in bl)
        idx, last = overlay_banners(cmd, fc, idx, last, bl, video_len, tmp, lambda b: (W - b["w"]) // 2, FPS)
    cy = top - D - 50
    # 3. गोल घेरे में एंकर
    pool = AN.clips()
    cmd += ["-stream_loop", "-1", "-t", f"{video_len:.3f}", "-i", pool[int(job.get("id") or 0) % len(pool)]]
    mk = Image.new("L", (D * 4, D * 4), 0)
    ImageDraw.Draw(mk).ellipse((0, 0, D * 4 - 1, D * 4 - 1), fill=255)
    mp = os.path.join(tmp, "cmask.png")
    mk.resize((D, D), Image.LANCZOS).save(mp)
    fc.append(f"[{idx}:v]fps={FPS},scale=-2:{H},crop={W}:{H},crop={CROP_S}:{CROP_S}:{CROP_X}:{CROP_Y},scale={D}:{D},setsar=1,"
              f"trim=duration={video_len:.3f},setpts=PTS-STARTPTS,format=rgba[an]")
    cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", mp]
    fc.append(f"[{idx + 1}:v]format=gray[am1];[an][am1]alphamerge[anc]")
    idx += 2
    fc.append(f"[{last}][anc]overlay={CX}:{cy}:eof_action=pass[s2]")
    rp = os.path.join(tmp, "cring.png")
    _ring_png(color, font_fn, rp)
    cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", rp]
    fc.append(f"[s2][{idx}:v]overlay={CX - 30}:{cy - 30}:eof_action=pass[s3]")
    idx += 1
    last = "s3"
    # 4. शीर्षक-पट्टी — हर स्लाइड पर बदलती
    t0 = 0.0
    for i, (txt, k) in enumerate(zip(texts, kick)):
        p = os.path.join(tmp, f"lt{i}.png")
        AN._lower_third(brand, txt, k, font_fn, color, p)
        a = max(0.0, t0 - (FADE / 2 if i else 0))
        b = t0 + durs[i] - FADE / 2 if i < n - 1 else video_len
        cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", p]
        fc.append(f"[{idx}:v]format=rgba,fade=t=in:st={a + 0.05:.3f}:d=0.3:alpha=1[l{i}]")
        fc.append(f"[{last}][l{i}]overlay=x='min(0\\,-60+(t-{a:.3f})*300)':y={AN.LT_Y}:enable='between(t\\,{a:.3f}\\,{b:.3f})'[lo{i}]")
        last = f"lo{i}"
        idx += 1
        t0 += durs[i] - FADE
    # 5. टिकर + प्रगति-पट्टी
    tk = os.path.join(tmp, "cticker.png")
    items = [str(brand.get("name") or ""), str(job.get("tag") or ""), str(job.get("date") or ""), str(brand.get("site") or ""),
             "लाइक • शेयर • फ़ॉलो"]
    one = ST.ticker_png(items, font_fn, color, tk)
    cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", tk]
    fc.append(f"[{last}][{idx}:v]overlay=x='-mod(t*140\\,{one})':y={AN.TICKER_Y}:eof_action=pass[vt]")
    idx += 1
    pb = os.path.join(tmp, "cpbar.png")
    Image.new("RGBA", (W, 10), color + (255,)).save(pb)
    cmd += ["-loop", "1", "-t", f"{video_len:.3f}", "-framerate", str(FPS), "-i", pb]
    fc.append(f"[vt][{idx}:v]overlay=x='-w+w*t/{video_len:.3f}':y=0:eof_action=pass,format=yuv420p[vf]")
    idx += 1
    amap = AN.mix_audio(cmd, fc, idx, audio_path, music_path, brand, video_len)
    script = os.path.join(tmp, "cgraph.txt")
    Path(script).write_text(";\n".join(fc), encoding="utf-8")
    cmd += ["-filter_complex_script", script, "-map", "[vf]", *amap, "-t", f"{video_len:.3f}", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]
    subprocess.run(cmd, check=True)
    return video_len
