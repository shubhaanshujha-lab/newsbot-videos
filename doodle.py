"""स्टिक-फ़िगर (सफ़ेद बोर्ड) और चॉक-बोर्ड कहानी: हर पंक्ति का अपना हाथ से बना जैसा AI रेखा-चित्र, जो "बनता हुआ" दिखता है।

चित्र Cloudflare की मुफ़्त सीमा से (imgguard.py की जाँच के साथ)। चित्र न बनें तो scenic.NoImages — बुलाने वाला पुराना sketch रूप बनाता है।
"""
import io, os, subprocess, tempfile

from PIL import Image, ImageChops, ImageDraw, ImageOps

import flat2d_news as flat2d
import imgguard
import strips
import scenic

W, H, FPS = scenic.W, scenic.H, scenic.FPS
S = 1000                      # चित्र का आकार (वीडियो में)
TOP = 620                     # चित्र कहाँ से शुरू
STYLE = ("simple hand-drawn whiteboard doodle, cute stick figure characters with round heads, dot eyes, expressive faces and single-line limbs, "
         "thick clean black marker outlines, a few small flat red and orange accents, recognisable props and place drawn as line art, "
         "pure plain white background, lots of empty space, no shading, no photo")
NOTE = ("These scenes are drawn as stick-figure doodles. Each prompt must name a different action, different props and a different place "
        "that literally match that line (for example a weighing scale with grain sacks, a phone with a tick mark, a bank building with coins), "
        "and the figures' emotion and pose. Avoid things that carry writing (papers, identity cards, passbooks, signboards, screens); "
        "show the idea with objects and actions instead (a bank building, coins, sacks, a queue ticket as a plain blank square).")


def _art(data_path: str, chalk: bool):
    """→ (पूरा चित्र बोर्ड के रंग पर, स्याही का मुखौटा)"""
    im = Image.open(data_path).convert("RGB").resize((S, S), Image.LANCZOS)
    im = im.point(lambda v: 255 if v > 226 else v)          # हल्का धूसर काग़ज़ → सफ़ेद
    ink = ImageOps.invert(im.convert("L")).point(lambda v: 0 if v < 24 else min(255, v * 2))
    r, g, b = im.split()
    colour = ImageChops.subtract(r, b).point(lambda v: 255 if v > 70 else 0)   # लाल/नारंगी हिस्से
    if chalk:
        line = Image.composite(Image.new("RGB", (S, S), (255, 213, 92)), Image.new("RGB", (S, S), (238, 244, 238)), colour)
        grain = Image.effect_noise((S, S), 70).point(lambda v: 255 if v > 100 else 120)   # चॉक जैसा दानेदार
        ink = ImageChops.multiply(ink, grain)
        return line, ink
    return im, ink


def _path(ink: Image.Image, row: int = 100) -> list:
    """कलम का रास्ता: सिर्फ़ जहाँ स्याही है, पट्टी-दर-पट्टी दाएँ-बाएँ।"""
    pts, right = [], True
    for y in range(0, S, row):
        bb = ink.crop((0, y, S, min(S, y + row))).point(lambda v: 255 if v > 30 else 0).getbbox()
        if not bb:
            continue
        x0, x1 = bb[0], bb[2]
        step = max(1, (x1 - x0) // 90)
        for k in range(step + 1):
            x = x0 + (x1 - x0) * k / step
            pts.append((x if right else x1 - (x - x0), y + row / 2 + (22 if k % 2 else -22)))
        right = not right
    return pts


def _board(chalk: bool, brand: dict) -> Image.Image:
    bg = Image.new("RGB", (W, H), (32, 62, 52) if chalk else (251, 250, 246))
    if chalk:
        noise = Image.effect_noise((W, H), 38).convert("RGB")
        bg = Image.blend(bg, noise, 0.06)
    d = ImageDraw.Draw(bg)
    d.rectangle([14, 14, W - 15, H - 15], outline=(150, 108, 64) if chalk else (190, 194, 200), width=28)
    fg = (238, 244, 238) if chalk else (30, 30, 34)
    scenic.draw_text(d, 70, 66, brand["name"], 40, 800, fg)
    tag = brand.get("ai_tag", "")
    scenic.draw_text(d, W - 70 - scenic.text_w(tag, 26, 700), 74, tag, 26, 700, fg)
    scenic.draw_text(d, W / 2, H - 112, brand.get("site", ""), 32, 700, fg, anchor_center=True)
    return bg


def _lines_img(text: str, size: int, fill, maxw: int = W - 160, maxlines: int = 4) -> list:
    out = []
    for ln in scenic.wrap(text, size, 800, maxw, maxlines):
        im = Image.new("RGBA", (W, int(size * 1.45)), (0, 0, 0, 0))
        scenic.draw_text(ImageDraw.Draw(im), W / 2, 4, ln, size, 800, fill, anchor_center=True)
        out.append(im)
    return out


def render_scene(brand, sc, i, dur, out, art, chalk, still_at=None):
    n = max(1, int(round(dur * FPS)))
    board = _board(chalk, brand)
    fg = (238, 244, 238, 255) if chalk else (30, 30, 34, 255)
    acc = (255, 213, 92, 255) if chalk else scenic._hex(brand["accent"])
    title = sc["kind"] == "title"
    head = _lines_img(sc.get("headline", ""), 72 if title else 62, fg)
    sub = _lines_img(sc["sub"], 46, acc, maxlines=2) if sc.get("sub") else []
    label = "मिथक" if sc["kind"] == "myth" else (f"{sc['num']}." if sc.get("num") else "")
    if label:
        head = _lines_img(label, 44, acc) + head
    rows = [(im, 170) for im in head]
    y, placed = 170, []
    for im in head + sub:
        placed.append((im, y))
        y += im.height
    top = max(TOP, y + 20)
    size = min(S, H - 150 - top)
    img_, ink, pts = None, None, []
    if art:
        img_, ink = art
        pts = _path(ink)
    mask = Image.new("L", (S, S), 0)
    md, done = ImageDraw.Draw(mask), 0
    t_text, t0, t1 = min(1.1, dur * .28), min(.7, dur * .18), max(1.0, dur * .68)

    def frame(k):
        nonlocal done
        t = k / FPS
        f = board.copy().convert("RGBA")
        d = ImageDraw.Draw(f)
        # शीर्षक: पंक्ति-दर-पंक्ति लिखा जाता है
        q = min(1.0, t / t_text) * len(placed)
        for j, (im, yy) in enumerate(placed):
            a = min(1.0, max(0.0, q - j))
            if a > 0:
                f.alpha_composite(im.crop((0, 0, max(1, int(W * a)), im.height)), (0, yy))
        u = min(1.0, max(0.0, (t - t_text) / .4))
        if u > 0 and placed:
            d.line([(300, y + 2), (300 + int(480 * u), y - 6)], fill=acc, width=9)
        if img_ is not None and pts:
            p = min(1.0, max(0.0, (t - t0) / (t1 - t0)))
            upto = int(p * (len(pts) - 1))
            if upto > done:
                md.line(pts[done:upto + 1], fill=255, width=132, joint="curve")
                done = upto
            shown = ImageChops.multiply(ink, mask) if p < 1 else ink
            pic = img_.convert("RGBA")
            pic.putalpha(shown)
            z = 1.0 + .05 * max(0.0, (t - t1) / max(dur - t1, .1))    # बनने के बाद धीरे पास
            sz = int(size * z)
            x0, y0 = (W - sz) // 2, top - (sz - size) // 2
            f.alpha_composite(pic.resize((sz, sz), Image.BILINEAR), (x0, y0))
            if 0 < p < 1:      # लिखने वाली कलम/चॉक
                px, py = x0 + pts[upto][0] * size / S, y0 + pts[upto][1] * size / S
                body = (238, 244, 238, 255) if chalk else (40, 44, 52, 255)
                d = ImageDraw.Draw(f)
                d.line([(px + 8, py + 10), (px + 130, py + 170)], fill=body, width=46)
                d.line([(px + 96, py + 128), (px + 130, py + 170)], fill=acc, width=50)
                d.ellipse([px - 6, py - 4, px + 24, py + 26], fill=acc)
        if i and t < .28:      # पिछला दृश्य डस्टर से पोंछने जैसा
            x = int(W * (t / .28))
            d = ImageDraw.Draw(f)
            d.rectangle([x, 150, W - 30, H - 150], fill=(32, 62, 52, 255) if chalk else (251, 250, 246, 255))
            d.rounded_rectangle([x - 70, H // 2 - 130, x + 20, H // 2 + 130], radius=24, fill=(150, 108, 64, 255))
        return f.convert("RGB")

    if still_at is not None:
        for k in range(int(still_at * FPS) + 1):
            fr = frame(k)
        fr.save(out, "JPEG", quality=92)
        return
    pr = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", *strips.scene_args(n / FPS), "-c:v", "libx264", "-crf", "20", "-preset", "veryfast",
                           "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    for k in range(n):
        pr.stdin.write(frame(k).tobytes())
    pr.stdin.close()
    if pr.wait() != 0:
        raise RuntimeError("ffmpeg विफल (doodle दृश्य)")


def scenes_from(job: dict) -> list:
    tpl = str(job.get("template") or "")
    lines = [l for l in job.get("lines", []) if l.strip()][:6]
    meta = " · ".join(x for x in (str(job.get("tag") or "").strip(), str(job.get("date") or "").strip()) if x)
    scenes = [{"kind": "title", "headline": str(job.get("hook") or ""), "sub": meta}]
    for l in lines:
        if "|" in l:
            a, z = (x.strip() for x in l.split("|", 1))
            scenes.append({"kind": "myth", "headline": a, "sub": "सच: " + z})
        else:
            scenes.append({"kind": "point", "headline": l})
    scenes.append({"kind": "outro", "headline": ""})
    return scenes


def render_news(job: dict, brand: dict, out_path: str, audio_path, music_path, durs: list, chalk: bool) -> float:
    b = flat2d.brand_from(brand)
    b["ai_tag"] = "AI चित्र"
    logo = None
    if b.get("logo_abs"):
        try:
            logo = Image.open(b["logo_abs"]).convert("RGBA")
        except Exception:
            logo = None
    scenes = scenes_from(job)
    assert len(durs) == len(scenes), f"durations {len(durs)} != scenes {len(scenes)}"
    body = [i for i, sc in enumerate(scenes) if sc["kind"] != "outro"]
    fresh = {body[k] for k in imgguard.slots(len(body), max(imgguard.per_video(), 6))}
    texts = [(sc["headline"] + " " + sc.get("sub", "")).strip() if i in fresh else "" for i, sc in enumerate(scenes)]
    imgguard.reset()
    base = scenic.PROMPT_SYSTEM
    scenic.PROMPT_SYSTEM = base + "\n" + scenic.NEWS_NOTE + "\n" + NOTE
    try:
        vis = scenic.visual_prompts(texts, str(job.get("hook") or ""), print)
    finally:
        scenic.PROMPT_SYSTEM = base
    with tempfile.TemporaryDirectory() as tmp:
        arts, last = {}, None
        for i in body:
            if i in fresh or last is None:
                scene = (vis[i] or {}).get("prompt") or scenes[i]["headline"]
                r = imgguard.make(scene, STYLE, 2000 + i * 41 + len(scenes[i]["headline"]), 768, 768, print)
                if r["data"]:
                    ip = os.path.join(tmp, f"d{i}.jpg")
                    Image.open(io.BytesIO(r["data"])).convert("RGB").save(ip, quality=95)
                    last = _art(ip, chalk)
                    arts[i] = last
                    continue
            if last is not None:      # वही चित्र शीशे जैसा उलटकर
                arts[i] = (ImageOps.mirror(last[0]), ImageOps.mirror(last[1]))
                imgguard.STATS["reused"] += 1
        print(imgguard.summary(), flush=True)
        if not arts:
            raise scenic.NoImages("आज AI चित्र नहीं बन पाए")
        files = []
        for i, sc in enumerate(scenes):
            f = os.path.join(tmp, f"s{i}.mp4")
            if sc["kind"] == "outro":
                scenic.render_scene(b, {"kind": "outro"}, i, 0.0, float(durs[i]), f, None, None, logo)
            else:
                render_scene(b, sc, i, float(durs[i]), f, arts.get(i), chalk)
            files.append(f)
        return scenic.join_mux(files, tmp, out_path, audio_path, music_path, durs)
