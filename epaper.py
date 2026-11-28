"""
ई-पेपर: अख़बार-शैली PDF ("डिजिटल प्रभात" / "डिजिटल संध्या" आदि)

  मुखपृष्ठ: मास्टहेड (नाम, ध्येय-वाक्य, वर्ष/अंक, दिनांक, RNI), प्रमुख ख़बर, संक्षेप में, इस अंक में (पृष्ठ संख्या सहित)
  भीतर:     हर खंड (जैसे बस्तर संभाग / छत्तीसगढ़ / देश) नए पृष्ठ से, तीन कॉलम, फ़ोटो, डेटलाइन
  अंत में:  इम्प्रिंट — स्वामी/प्रकाशक/मुद्रक/संपादक, पता, RNI, संपर्क
  हर पृष्ठ के नीचे: संस्करण का नाम, दिनांक, पृष्ठ X/Y

Chrome (GitHub पर पहले से) से छपता है, ताकि हिंदी के संयुक्ताक्षर सही रहें।
अकेले चलाकर जाँच:  python epaper.py sample_epaper.json out.pdf
"""
from __future__ import annotations

import base64
import html
import io
import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

from focal import faces_attr
from PIL import Image

ROOT = Path(__file__).resolve().parent
FONT_DIR = ROOT / "fonts"
EP_FONTS = {
    "masthead.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/rozhaone/RozhaOne-Regular.ttf",
    # सामान्य (static) फ़ॉन्ट — variable फ़ॉन्ट कुछ Chrome में नहीं चलते और हिंदी की जगह बॉक्स आते हैं
    "body-400.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/martel/Martel-Regular.ttf",
    "body-700.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/martel/Martel-Bold.ttf",
    "body-800.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/martel/Martel-ExtraBold.ttf",
}
SECTION_NAMES = {"v": "विशेष", "b": "बस्तर संभाग", "s": "प्रदेश", "n": "देश"}
H = html.escape


def ensure_ep_fonts() -> None:
    """फ़ॉन्ट रिपॉज़िटरी के assets/fonts में साथ आते हैं (डाउनलोड पर निर्भर नहीं); न हों तो डाउनलोड"""
    FONT_DIR.mkdir(exist_ok=True)
    for name, url in EP_FONTS.items():
        p = FONT_DIR / name
        bundled = ROOT / "assets" / "fonts" / name
        if bundled.exists() and bundled.stat().st_size > 50000:
            p.write_bytes(bundled.read_bytes())
            continue
        if not p.exists() or p.stat().st_size < 50000:
            req = urllib.request.Request(url, headers={"User-Agent": "NewsBot-EPaper"})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
            if data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
                raise RuntimeError(f"फ़ॉन्ट सही नहीं मिला: {name}")
            p.write_bytes(data)


def prep_image(path: str, out: Path, max_w: int = 1400) -> str | None:
    """फ़ोटो छोटी करके (PDF हल्की रहे) JPG में"""
    try:
        im = Image.open(path)
        im.load()
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, "white")
            bg.paste(im, mask=im.getchannel("A"))
            im = bg
        im = im.convert("RGB")
        if im.width < 300:
            return None
        if im.width > max_w:
            im = im.resize((max_w, round(im.height * max_w / im.width)), Image.LANCZOS)
        im.save(out, quality=78, optimize=True, progressive=True)
        return out.name
    except Exception:  # noqa: BLE001
        return None


def para_html(text: str) -> str:
    return "<p>" + H(text.strip()) + "</p>"


def credit_html(st: dict) -> str:
    """समाचार-पत्रों जैसी पंक्ति: "4thcolumn | जगदलपुर" (पहले पैराग्राफ़ के ऊपर)"""
    if not st.get("credit_name") and not st.get("place"):
        return ""
    name = f"<b>{H(st['credit_name'])}</b>" if st.get("credit_name") else ""
    sep = " <span class='cs'>|</span> " if name and st.get("place") else ""
    return f"<div class='credit'>{name}{sep}{H(st.get('place') or '')}</div>"


def first_paras(st: dict, body: list) -> list[str]:
    out = []
    for i, b in enumerate(body):
        t = H(str(b).strip())
        if i == 0 and st.get("date_short"):
            t = f"<b class='dl'>{H(st['date_short'])}।</b> " + t
        out.append(f"<p>{t}</p>")
    if out:
        out[0] = credit_html(st) + out[0]
    return out


def short_link(st_or_url) -> str:
    # "पूरी ख़बर" का छोटा, पढ़ने लायक पता: 4thcolumn.in/news/1275 (पोर्टल सही slug पर अपने-आप भेज देता है)
    u = st_or_url if isinstance(st_or_url, str) else (st_or_url.get("short_url") or st_or_url.get("url") or "")
    u = re.sub(r"^https?://(www\.)?", "", str(u)).rstrip("/")
    m = re.match(r"^([^/]+/news/\d+)(/|$)", u)
    if m:
        return m.group(1)
    return u if len(u) <= 42 else u[:40].rstrip("/-") + "…"


def norm_head(t: str) -> set:
    # शीर्षक के शब्द (दोहराव पकड़ने के लिए) — विराम और छोटे शब्द हटाकर
    t = re.sub(r"[^\wऀ-ॿ]+", " ", str(t)).lower()
    stop = {"में", "की", "के", "का", "को", "से", "पर", "और", "ने", "है", "हैं", "एवं", "तथा", "लिए", "द्वारा", "एक"}
    return {w for w in t.split() if len(w) > 1 and w not in stop}


def dedupe_stories(stories: list) -> list:
    # एक ही ख़बर दो-तीन बार (जनसंपर्क की अलग-अलग विज्ञप्तियाँ) — एक रखें: अहम / फ़ोटो वाली / लंबी
    def score(s):
        return ((s.get("priority") or 0), 1 if (s.get("image") or s.get("img")) else 0,
                sum(len(str(b)) for b in (s.get("body") or [])))
    keep = []
    for st in sorted(stories, key=score, reverse=True):
        w = norm_head(st.get("headline", ""))
        pl = (st.get("district") or st.get("place") or "").strip()
        dup = any(w and k[1] and len(w & k[1]) >= 4 and len(w & k[1]) / max(1, min(len(w), len(k[1]))) >= 0.75
                  and not (pl and k[2] and pl != k[2]) for k in keep)  # अलग ज़िलों की एक-जैसी ख़बरें अलग रहें
        if not dup:
            keep.append((st, w, pl))
    ids = {id(k[0]) for k in keep}
    return [s for s in stories if id(s) in ids]  # मूल क्रम बना रहे


def story_html(st: dict, cls: str = "", lead_limit: int = 0) -> str:
    """एक ख़बर; lead_limit > 0 हो तो उतने अक्षर तक का पाठ (मुखपृष्ठ के लिए)"""
    body = [b for b in (st.get("body") or []) if str(b).strip()]
    if lead_limit:
        out, n = [], 0
        for b in body:
            if n + len(b) > lead_limit and out:
                break
            out.append(b)
            n += len(b)
        more = len(out) < len(body)
        body = out
    else:
        more = False
    paras = first_paras(st, body)
    fig = ""
    if st.get("img"):
        r = float(st.get("img_ratio") or 1.5)
        # फ़ोटो जितनी चौड़ी है उसके क़रीब का खाँचा: बहुत चौड़ी → 21:9, सामान्य → 3:2, खड़ी/चौकोर → 4:3 या 1:1
        if "top" in cls:
            asp = "21/9" if r >= 1.9 else ("16/9" if r >= 1.6 else ("3/2" if r >= 1.2 else "4/3"))
        else:
            asp = "3/2" if r >= 1.3 else ("4/3" if r >= 1.0 else "1/1")
        fig = (f"<figure><img src='{H(st['img'])}' style='aspect-ratio:{asp}' data-f='{st.get('img_f', '')}'>"
               f"<figcaption>{H(st.get('caption') or '')}</figcaption></figure>")
    hl = ""
    if "top" in cls and st.get("highlights"):
        hl = "<ul class='hl'>" + "".join(f"<li>{H(x)}</li>" for x in st["highlights"][:3]) + "</ul>"
    tail = (f"<p class='more'>पूरी ख़बर: {H(short_link(st))}</p>"
            if (more or "brief" in cls) and (st.get("short_url") or st.get("url")) else "")
    mk = f"<span class='mk'>QQ{st['id']}QQ</span>"
    # ऊपर की छोटी लाल पंक्ति: जगह • विषय — पाठक पहली नज़र में जाने कि ख़बर कहाँ/किस बारे में है
    kick = st.get("kicker") or " • ".join(x for x in [st.get("place") or st.get("district") or "", st.get("topic") or ""] if x and x not in ("राष्ट्रीय", "प्रदेश"))
    kicker = f"<div class='kicker'>{H(kick)}</div>" if kick else ""
    # फ़ोटो नहीं, पर बड़ी ख़बर: एक "मुख्य बात" बड़े अक्षरों में — आँख को रुकने की जगह
    if not st.get("img") and "big" in cls and st.get("highlights") and len(paras) >= 3:
        paras = paras[:2] + [f"<blockquote class='pq'>{H(st['highlights'][0])}</blockquote>"] + paras[2:]
    if "top" in cls:  # खंड की मुख्य ख़बर: शीर्षक और फ़ोटो पूरी चौड़ाई में, पाठ कॉलमों में
        if fig and float(st.get("img_ratio") or 1.5) < 1.2:
            # खड़ी/चौकोर फ़ोटो पूरी चौड़ाई में आधा पृष्ठ खा जाती है — पहले कॉलम में पूरी दिखे
            va = "4/5" if float(st.get("img_ratio") or 1) < 0.9 else "1/1"
            vfig = (f"<figure class='vert'><img src='{H(st['img'])}' style='aspect-ratio:{va}' data-f='{st.get('img_f', '')}'>"
                    f"<figcaption>{H(st.get('caption') or '')}</figcaption></figure>")
            return (f"<div class='span'>{mk}{kicker}<h2 class='h-top'>{H(st['headline'])}</h2>"
                    f"<p class='deck'>{H(st.get('summary') or '')}</p></div>"
                    f"<article class='story'>{vfig}{hl}{''.join(paras)}{tail}</article>")
        topfig = fig.replace("<figure>", "<figure class='topfig'>", 1)
        return (f"<div class='span'>{mk}{kicker}<h2 class='h-top'>{H(st['headline'])}</h2>"
                f"<p class='deck'>{H(st.get('summary') or '')}</p>{topfig}</div>"
                f"<article class='story'>{hl}{''.join(paras)}{tail}</article>")
    # शीर्षक अकेला न छूटे (break-after: avoid); फ़ोटो अलग ब्लॉक, ताकि कॉलम में कम जगह छूटे
    return (f"<article class='story {cls}'><div class='head'>{mk}{kicker}<h2>{H(st['headline'])}</h2></div>{fig}"
            f"{''.join(paras)}{tail}</article>")


def page_size(name: str) -> tuple[str, str]:
    return ("297mm", "420mm") if str(name).upper() == "A3" else ("210mm", "297mm")


def css(job: dict, fonts_inline: bool = False) -> str:
    c = job.get("brand", {}).get("color") or "#b3261e"
    w, h = page_size(job.get("page_size", "A4"))
    a3 = w == "297mm"
    base = 10.6 if not a3 else 11.5
    return f"""
@font-face {{ font-family: 'NBMast'; src: url('fonts/masthead.ttf'); }}
@font-face {{ font-family: 'NBBody'; src: url('fonts/body-400.ttf'); font-weight: 400; }}
@font-face {{ font-family: 'NBBody'; src: url('fonts/body-700.ttf'); font-weight: 600 700; }}
@font-face {{ font-family: 'NBBody'; src: url('fonts/body-800.ttf'); font-weight: 800 900; }}
@page {{ size: {w} {h}; margin: 11mm 10mm 14mm 10mm; }}
* {{ box-sizing: border-box; }}
html {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
body {{ margin: 0; font-family: 'NBBody'; font-size: {base - .6}pt; line-height: 1.62; color: #161616; }}
:root {{ --brand: {c}; --rule: #1d1d1d; --soft: #f4efe9; }}
.mk {{ font-size: 1px; color: #fff; position: absolute; }}
p {{ margin: 0 0 .45em; padding-top: .06em; text-align: justify; }}
.dl {{ font-weight: 700; }}
.credit {{ font-size: .86em; font-weight: 700; color: #333; margin: .4mm 0 .8mm; break-after: avoid; letter-spacing: .2pt; }}
.credit b {{ color: var(--brand); font-weight: 800; }}
.credit .cs {{ color: #999; font-weight: 400; margin: 0 .5mm; }}

/* ── मास्टहेड ── */
.mast {{ text-align: center; border-bottom: 3px double var(--rule); padding-bottom: 2mm; position: relative; }}
.mast .topline {{ display: flex; justify-content: space-between; font-size: 8.4pt; color: #333; border-bottom: 1px solid var(--rule); padding-bottom: 1mm; margin-bottom: 1mm; }}
.mast .name {{ padding: 0 38mm; font-family: 'NBMast', 'NBBody'; font-size: {60 if not a3 else 92}pt; line-height: 1.02; color: var(--brand); letter-spacing: .5pt; margin: 1mm 0 0; }}
.mast .logo {{ position: absolute; left: 0; top: 9mm; max-height: 20mm; max-width: 34mm; }}
.mast .name.img {{ padding: 1mm 38mm 0; }}
.mast .mastimg {{ max-height: 26mm; max-width: 100%; display: inline-block; vertical-align: middle; }}
.sechead .slogo {{ height: 7mm; max-width: 28mm; object-fit: contain; vertical-align: middle; margin-right: 2mm; }}
.imprint .ilogo {{ height: 6mm; vertical-align: middle; margin-right: 2mm; }}
.mast .ear {{ position: absolute; right: 0; top: 9mm; width: 36mm; border: 1px solid var(--rule); padding: 1.5mm; font-size: 7.6pt; line-height: 1.3; text-align: left; }}
.mast .ear b {{ color: var(--brand); }}
.mast .tag {{ font-size: 10pt; font-style: italic; color: #333; margin-top: .5mm; }}
.ribbon {{ display: flex; justify-content: space-between; font-size: 8.6pt; font-weight: 600; border-bottom: 1px solid var(--rule); padding: 1mm 0; }}
.edition {{ background: var(--brand); color: #fff; font-size: 9pt; font-weight: 600; padding: 1mm 3mm; margin: 2mm 0 3mm; display: flex; justify-content: space-between; }}

/* ── मुखपृष्ठ ── */
.front {{ break-after: page; height: calc({h} - 25mm); overflow: hidden; display: flex; flex-direction: column; }}
.front .grid {{ display: grid; grid-template-columns: 1fr 52mm; gap: 4mm; flex: 1; min-height: 0; }}
.front .lead h1 {{ font-size: {30 if not a3 else 40}pt; line-height: 1.26; padding-top: .2em; font-weight: 800; margin: 0 0 2mm; font-stretch: 85%; }}
.front .lead .deck {{ font-size: 12pt; font-weight: 600; color: #333; margin-bottom: 2mm; }}
.front .lead {{ overflow: hidden; min-height: 0; display: flex; flex-direction: column; }}
.front .lead figure img {{ width: 100%; height: {66 if not a3 else 120}mm; aspect-ratio: auto; object-fit: cover; }}
.front .lead .txt {{ flex: 1; min-height: 0; overflow: hidden; }}
.front .lead .txt {{ columns: 2; column-gap: 5mm; column-rule: 1px solid #bbb; }}
.side {{ border-left: 1px solid var(--rule); padding-left: 3mm; font-size: 9pt; }}
.side h3, .briefs h3 {{ font-size: 10.5pt; background: var(--rule); color: #fff; padding: .8mm 2mm; margin: 0 0 2mm; font-weight: 700; }}
.side .ix-sec {{ font-weight: 800; color: var(--brand); margin: 2mm 0 .5mm; font-size: 9.5pt; }}
.side {{ overflow: hidden; min-height: 0; }}
.side .ix {{ display: flex; gap: 2mm; line-height: 1.5; margin-bottom: 1.2mm; font-size: 8.6pt; }}
.side .ix span:first-child {{ flex: 1; }}
.side .ix .pg {{ font-weight: 700; white-space: nowrap; }}
.briefs {{ margin-top: 3mm; border-top: 2px solid var(--rule); padding-top: 2mm; }}
.briefs .row {{ columns: 3; column-gap: 5mm; column-rule: 1px solid #bbb; }}
.briefs .story h2 {{ font-size: 11.5pt; }}

/* ── खंड ── */
.sec.cont {{ break-before: auto !important; margin-top: 6mm; }}
.sec {{ break-before: page; columns: {3 if not a3 else 4}; column-gap: 5mm; column-rule: 1px solid #bbb; column-fill: balance; }}
.sechead {{ column-span: all; display: flex; align-items: flex-end; justify-content: space-between; border-bottom: 3px solid var(--brand); margin-bottom: 3mm; padding-bottom: 1mm; }}
.sechead .t {{ font-family: 'NBMast', 'NBBody'; font-size: 26pt; color: var(--brand); line-height: 1; }}
.sechead .d {{ font-size: 8.6pt; font-weight: 600; color: #333; }}
.span {{ column-span: all; margin-bottom: 2mm; break-inside: avoid; }}
.span figure.topfig img {{ max-height: {125 if a3 else 88}mm; object-fit: cover; }}
.sechead {{ break-after: avoid; page-break-after: avoid; }}
.kicker {{ font-size: 8.4pt; font-weight: 700; color: var(--brand); text-transform: none; margin-bottom: .5mm; }}
h2 {{ font-size: 13.5pt; line-height: 1.32; padding-top: .28em; font-weight: 800; margin: 0 0 1mm; font-stretch: 88%; break-after: avoid; break-inside: avoid; }}
.head {{ break-inside: avoid; break-after: avoid; }}
p {{ orphans: 2; widows: 2; }}
h2.h-top {{ font-size: {24 if not a3 else 32}pt; line-height: 1.28; }}
.deck {{ font-size: 11pt; font-weight: 600; color: #333; text-align: left; }}
.story {{ margin-bottom: 3mm; padding-bottom: 2.5mm; border-bottom: 1px solid #999; }}
.story.big h2 {{ font-size: 16pt; }}
.story.cont h2 {{ font-size: 13pt; }}
.story.cont .kicker::before {{ content: '◂ '; }}
figure {{ margin: 0 0 2mm; break-inside: avoid; }}
figure img {{ width: 100%; display: block; aspect-ratio: 3/2; object-fit: cover; }}
figure.wide img {{ aspect-ratio: 21/9; }}
figcaption {{ font-size: 7.6pt; color: #444; margin-top: .6mm; font-style: italic; }}
.hl {{ background: var(--soft); border-left: 3px solid var(--brand); margin: 0 0 2mm; padding: 1.5mm 2mm 1.5mm 5mm; font-size: 9.6pt; font-weight: 600; }}
.hl li {{ margin-bottom: .6mm; }}
.more {{ font-size: 8pt; color: #444; text-align: left; word-break: break-all; }}
/* ── संक्षेप में (खंड के अंदर) ── */
.sbriefs {{ break-inside: auto; border-top: 3px double var(--brand); background: var(--soft); padding: 1.5mm 2.5mm 1mm; margin: 0 0 3mm; }}
.sbh {{ font-family: 'NBMast', 'NBBody'; color: var(--brand); font-size: 13pt; margin-bottom: 1mm; break-after: avoid; }}
.bf {{ break-inside: avoid; padding: 1.2mm 0 1.6mm; border-bottom: 1px dotted #999; }}
.bf:last-child {{ border-bottom: 0; }}
.bf h4 {{ font-size: 11pt; line-height: 1.3; margin: 0 0 .6mm; font-weight: 800; }}
.bf p {{ font-size: 9.4pt; line-height: 1.45; margin: 0; text-align: left; }}
.bf .more {{ font-size: 7.4pt; margin-top: .4mm; }}
/* बड़ी ख़बर में "मुख्य बात" */
.pq {{ break-inside: avoid; margin: 2mm 0 2.5mm; padding: 2mm 0 2mm 3mm; border-left: 4px solid var(--brand); font-family: 'NBMast', 'NBBody'; font-size: 13pt; line-height: 1.35; color: #222; }}

/* ── विज्ञापन ── */
.ad {{ position: relative; break-inside: avoid; border: 1px solid #888; padding: 1.2mm; margin: 0 0 3mm; background: #fff; }}
.ad img {{ width: 100%; display: block; }}
.ad.banner {{ column-span: all; margin-top: 2mm; }}
.ad.banner img {{ max-height: 70mm; object-fit: contain; }}
.adl {{ position: absolute; top: -2.2mm; left: 2mm; background: #fff; padding: 0 1mm; font-size: 6.5pt; color: #555; letter-spacing: .3pt; }}
.ad.house {{ border: 1.5px dashed var(--brand); background: var(--soft); text-align: center; }}
.ad.house .hb {{ padding: 4mm 2mm; }}
.ad.house .h1 {{ font-size: 8.5pt; font-weight: 700; letter-spacing: .4pt; color: #555; }}
.ad.house .h2 {{ font-family: 'NBMast', 'NBBody'; font-size: 15pt; color: var(--brand); line-height: 1.25; margin: 1mm 0; }}
.ad.house .h3 {{ font-weight: 700; font-size: 10pt; }}
.ad.house.banner .hb {{ padding: 3mm; }}
.ad.house.compact .hb {{ padding: 2mm 1mm; }}
.ad.house.compact .h2 {{ font-size: 12pt; margin: 0; }}
.ad.house.compact .h3 {{ font-size: 8.5pt; }}
.ad.house {{ display: flex; flex-direction: column; justify-content: center; overflow: hidden; }}
.tailrow {{ column-span: all; display: grid; gap: 4mm; margin-top: 3mm; break-inside: avoid; }}
/* संपादकीय भराव */
.fx {{ break-inside: avoid; overflow: hidden; margin: 0 0 3mm; padding: 2mm 2.5mm; border-top: 2.5px solid var(--brand); border-bottom: 1px solid #999;
       background: var(--soft); display: flex; flex-direction: column; justify-content: center; font-size: 9pt; line-height: 1.45; }}
.fx .fx-h {{ font-weight: 800; color: var(--brand); font-size: 8.5pt; letter-spacing: .3pt; margin-bottom: 1mm; }}
.fx-saying {{ text-align: center; background: #fff; }}
.fx-saying .fx-q {{ font-family: 'NBMast', 'NBBody'; font-size: 12pt; line-height: 1.4; color: #222; }}
.fx-saying .fx-m {{ font-size: 8.6pt; color: #444; margin-top: 1mm; }}
.fx .fx-src {{ font-size: 8pt; color: #555; margin-top: 1mm; font-weight: 600; }}
.fx-pull {{ background: #fff; border-left: 0; }}
.fx-pull .fx-q {{ font-size: 11.5pt; font-weight: 700; line-height: 1.4; }}
.fx-pull .fx-q::before {{ content: '“'; color: var(--brand); font-size: 20pt; line-height: 0; vertical-align: -6pt; margin-right: 1mm; }}
.fx-promo {{ flex-direction: row; align-items: center; gap: 2.5mm; }}
.fx-promo .qr {{ flex: none; background: #fff; }}
.fx-promo .fx-t {{ font-family: 'NBMast', 'NBBody'; font-size: 12pt; color: var(--brand); line-height: 1.25; }}
.fx-promo .fx-s {{ font-size: 8.6pt; color: #333; }}
.fx-promo .fx-u {{ font-size: 8.2pt; font-weight: 700; word-break: break-all; margin-top: .5mm; }}
.fx-help table {{ width: 100%; border-collapse: collapse; font-size: 8.8pt; }}
.fx-help td {{ padding: .6mm 0; border-bottom: 1px dotted #aaa; }}
.fx-help td:first-child {{ font-weight: 800; color: var(--brand); width: 13mm; font-size: 10pt; }}
.fx-cyber ul {{ margin: 0; padding-left: 4mm; font-size: 8.6pt; }}
.fx-cyber li {{ margin-bottom: .6mm; }}
.connect {{ column-span: all; break-inside: avoid; border-top: 3px solid var(--brand); border-bottom: 1px solid #999; background: var(--soft); padding: 2mm 3mm; margin: 3mm 0; display: flex; flex-direction: column; justify-content: center; }}
.connect .cnh {{ font-family: 'NBMast', 'NBBody'; font-size: 14pt; color: var(--brand); margin-bottom: 1.5mm; }}
.connect .cnr {{ display: grid; gap: 4mm; }}
.connect .cn {{ display: flex; gap: 2mm; align-items: center; font-size: 8.4pt; }}
.connect .cn .qr {{ flex: none; background: #fff; }}
.connect .fx-t {{ font-weight: 800; font-size: 10pt; color: #222; }}
.connect .fx-u {{ font-weight: 700; word-break: break-all; }}
.fx-index {{ column-span: all; justify-content: flex-start; background: #fff; }}
.fx-index ul {{ margin: 0; padding: 0; list-style: none; column-gap: 6mm; column-rule: 1px solid #ccc; }}
.fx-index li {{ display: flex; justify-content: space-between; gap: 3mm; font-size: 9.4pt; padding: .9mm 0; border-bottom: 1px dotted #aaa; break-inside: avoid; }}
.fx-index li b {{ color: var(--brand); white-space: nowrap; }}
.fx-orn {{ break-inside: avoid; display: flex; align-items: center; justify-content: center; margin: 0 0 2mm; }}
.fx-orn span {{ color: var(--brand); font-size: 9pt; display: flex; align-items: center; gap: 3mm; width: 100%; }}
.fx-orn span::before, .fx-orn span::after {{ content: ''; flex: 1; border-top: 1px solid #999; }}
.lhl {{ break-inside: avoid; border-top: 2px solid var(--brand); background: var(--soft); padding: 1.5mm 2.5mm; margin-top: 2mm; font-size: 9.6pt; }}
.lhl b {{ color: var(--brand); font-size: 9pt; }}
.lhl ul {{ margin: .5mm 0 0; padding-left: 4.5mm; }}
.tailrow .ad {{ margin: 0; }}
.tailrow .ad img {{ width: 100%; }}
.sidead {{ margin-top: 3mm; }}
.frontad {{ margin-top: 2mm; }}
.frontad .ad.banner img {{ max-height: 38mm; }}

/* ── इम्प्रिंट ── */
.imprint {{ column-span: all; break-inside: avoid; margin-top: 4mm; border-top: 3px double var(--rule); padding-top: 2mm; font-size: 8.2pt; line-height: 1.45; color: #222; }}
.imprint b {{ color: #000; }}
.imprint .name {{ font-family: 'NBMast', 'NBBody'; font-size: 15pt; color: var(--brand); }}
"""


SECTION_KEYS = ("v", "b", "s", "n")  # v = रविवार विशेषांक का "विशेष" लेख (सबसे पहले)


def section_of(st: dict) -> str:
    return st.get("section") if st.get("section") in SECTION_KEYS else "s"


def drop_shared_images(image_paths: dict) -> dict:
    """एक ही फ़ोटो कई ख़बरों में हो (जैसे विभाग का लोगो), तो वह असली फ़ोटो नहीं — हटा दें"""
    import hashlib
    seen: dict[str, list] = {}
    for sid, p in image_paths.items():
        try:
            h = hashlib.md5(Path(p).read_bytes()).hexdigest()
        except OSError:
            continue
        seen.setdefault(h, []).append(sid)
    keep = {}
    for ids in seen.values():
        if len(ids) == 1:
            keep[ids[0]] = image_paths[ids[0]]
    return keep


def ad_html(ad: dict, kind: str) -> str:
    img = f"<img src='{H(ad['file'])}' alt='{H(ad.get('title') or 'विज्ञापन')}'>"
    if ad.get("link"):
        img = f"<a href='{H(ad['link'])}'>{img}</a>"
    return f"<div class='ad {kind}'><span class='adl'>विज्ञापन</span>{img}</div>"


def house_html(house: dict, kind: str = "box", compact: bool = False) -> str:
    contact = " • ".join(x for x in [house.get("phone", ""), house.get("email", "")] if x)
    if compact:  # छोटी जगह (24-38 मिमी) के लिए एक-दो पंक्ति वाला रूप
        return (f"<div class='ad house {kind} compact'><span class='adl'>विज्ञापन</span><div class='hb'>"
                f"<div class='h2'>{H(house.get('text') or 'अपने व्यवसाय का विज्ञापन यहाँ दें')}</div>"
                f"<div class='h3'>{H(contact)}</div></div></div>")
    return (f"<div class='ad house {kind}'><span class='adl'>विज्ञापन</span><div class='hb'><div class='h1'>विज्ञापन हेतु संपर्क करें</div>"
            f"<div class='h2'>{H(house.get('text') or 'अपने व्यवसाय का विज्ञापन यहाँ दें')}</div>"
            f"<div class='h3'>{H(contact)}</div></div></div>")


# ── संपादकीय भराव: कॉलम के नीचे छूटी जगह में (विज्ञापन न हो तो) ──
# सूक्तियाँ: सिर्फ़ प्राचीन/सार्वजनिक (कबीर, रहीम, तुलसी, संस्कृत ग्रंथ) — स्रोत के साथ
SAYINGS = [
    ("सत्यमेव जयते नानृतम्।", "सत्य की ही विजय होती है, असत्य की नहीं।", "मुण्डकोपनिषद्"),
    ("उद्यमेन हि सिध्यन्ति कार्याणि न मनोरथैः।", "काम परिश्रम से पूरे होते हैं, केवल इच्छा करने से नहीं।", "हितोपदेश"),
    ("विद्या ददाति विनयम्।", "विद्या मनुष्य को विनम्र बनाती है।", "हितोपदेश"),
    ("वसुधैव कुटुम्बकम्।", "सारी पृथ्वी ही एक परिवार है।", "महोपनिषद्"),
    ("धीरे-धीरे रे मना, धीरे सब कुछ होय। माली सींचे सौ घड़ा, ऋतु आए फल होय॥", "धैर्य रखें — हर काम अपने समय पर ही फल देता है।", "कबीर"),
    ("ऐसी वाणी बोलिए, मन का आपा खोय। औरन को शीतल करै, आपहुँ शीतल होय॥", "अहंकार छोड़कर मीठा बोलें — दूसरों को भी सुख, अपने को भी।", "कबीर"),
    ("काल करे सो आज कर, आज करे सो अब। पल में परलय होएगी, बहुरि करेगा कब॥", "काम को टालें नहीं — समय का कोई भरोसा नहीं।", "कबीर"),
    ("बड़ा हुआ तो क्या हुआ, जैसे पेड़ खजूर। पंथी को छाया नहीं, फल लागे अति दूर॥", "बड़ा होना तभी सार्थक है जब दूसरों के काम आएँ।", "कबीर"),
    ("रहिमन धागा प्रेम का, मत तोड़ो चटकाय। टूटे से फिर ना मिले, मिले गाँठ परि जाय॥", "रिश्ते सहेजकर रखें — टूटकर जुड़ें तो गाँठ रह जाती है।", "रहीम"),
    ("रहिमन देखि बड़ेन को, लघु न दीजिए डारि। जहाँ काम आवे सुई, कहा करे तरवारि॥", "छोटी चीज़ या छोटे व्यक्ति को कम न आँकें।", "रहीम"),
    ("परहित सरिस धरम नहिं भाई। पर पीड़ा सम नहिं अधमाई॥", "दूसरों की भलाई से बड़ा धर्म नहीं, किसी को दुख देने से बड़ा पाप नहीं।", "तुलसीदास, रामचरितमानस"),
    ("अहिंसा परमो धर्मः।", "अहिंसा ही सबसे बड़ा धर्म है।", "महाभारत"),
]
HELPLINES = [("112", "आपात सहायता — पुलिस, दमकल, एम्बुलेंस"), ("108", "एम्बुलेंस"), ("1098", "चाइल्डलाइन (बच्चों की सहायता)"),
             ("181", "महिला हेल्पलाइन"), ("1930", "साइबर ठगी की शिकायत"), ("14567", "एल्डर लाइन (बुज़ुर्गों के लिए)")]
CYBER_TIPS = ["OTP, PIN या पासवर्ड किसी को न बताएँ — बैंक कभी नहीं पूछता।", "अनजान लिंक, APK फ़ाइल या QR कोड से भुगतान न करें।",
              "इनाम, लॉटरी या \"डिजिटल अरेस्ट\" वाले फ़ोन पर भरोसा न करें।", "ठगी हो तो तुरंत 1930 पर फ़ोन करें या cybercrime.gov.in पर शिकायत करें।"]


def qr_img(url: str, mm: float = 20) -> str:
    """QR कोड (segno, बिना इंटरनेट) — न बने तो ख़ाली"""
    try:
        import segno
        return f"<img class='qr' style='width:{mm:.0f}mm;height:{mm:.0f}mm' src='{segno.make(url, error='m').svg_data_uri(scale=4, border=1, dark='#111')}'>"
    except Exception:  # noqa: BLE001
        return ""


class Fillers:
    """कॉलम/खंड के अंत की ख़ाली जगह के लिए बारी-बारी: अपनी सेवाएँ (QR), सूक्ति, इस अंक से, हेल्पलाइन, साइबर सावधानी"""
    ORDER = ["promo", "saying", "pull", "help", "promo", "cyber", "saying", "pull"]
    MIN = {"promo": 30, "saying": 24, "pull": 28, "help": 46, "cyber": 50}

    def __init__(self, job: dict, pages: dict, lead_id=None):
        f = job.get("fillers") or {}
        self.on = bool(f.get("on"))
        self.promos = [p for p in (f.get("promos") or []) if p.get("url")]
        self.pages = pages
        self.k = self.pi = self.si = self.qi = 0
        self.used_pull: set = set()
        self.once: set = set()
        self.all_st = sorted([st for st in job.get("stories", []) if st.get("id") != lead_id], key=lambda st: -(st.get("priority") or 0))
        self.pullable = [st for st in job.get("stories", []) if st.get("highlights") and st.get("id") != lead_id]
        self.sec_names = job.get("section_names") or {}
        self.seed = sum(map(ord, str(job.get("date", "")) + str(job.get("name", ""))))  # हर अंक में अलग सूक्ति, हर दौर में वही

    def _box(self, cls: str, inner: str, h: float) -> str:
        return f"<div class='fx {cls}' style='height:{h:.1f}mm'>{inner}</div>"

    def make(self, kind: str, h: float, sec: str | None = None, avoid=None) -> str:
        if kind == "promo" and self.promos and self.pi < len(self.promos):  # हर QR अंक में एक ही बार
            p = self.promos[self.pi]
            self.pi += 1
            qr = qr_img(p["url"], min(22, max(14, h - 12))) if h >= 30 else ""
            short = re.sub(r"^https?://(www\.)?", "", p["url"]).rstrip("/")
            return self._box("fx-promo", f"{qr}<div><div class='fx-t'>{H(p.get('title', ''))}</div><div class='fx-s'>{H(p.get('text', ''))}</div>"
                             f"<div class='fx-u'>{H(short)}</div></div>", h)
        if kind == "saying":
            t, m, src = SAYINGS[(self.si + self.seed) % len(SAYINGS)]
            self.si += 1
            return self._box("fx-saying", f"<div class='fx-h'>सुविचार</div><div class='fx-q'>“{H(t)}”</div>"
                             + (f"<div class='fx-m'>{H(m)}</div>" if h >= 34 else "") + f"<div class='fx-src'>— {H(src)}</div>", h)
        if kind == "pull":
            for st in self.pullable:
                if st["id"] in self.used_pull or st["id"] == avoid or (sec and section_of(st) == sec and len(self.pullable) > 3):
                    continue
                pg = self.pages.get(str(st["id"]))
                if not pg:
                    continue
                self.used_pull.add(st["id"])
                return self._box("fx-pull", f"<div class='fx-h'>इस अंक से</div><div class='fx-q'>{H(st['highlights'][0])}</div>"
                                 f"<div class='fx-src'>{H(st['headline'][:60])}{'…' if len(st['headline']) > 60 else ''} — पृष्ठ {pg}</div>", h)
            return ""
        if kind == "help":
            rows = "".join(f"<tr><td>{n}</td><td>{H(t)}</td></tr>" for n, t in HELPLINES[: max(3, min(6, int((h - 12) // 6)))])
            return self._box("fx-help", f"<div class='fx-h'>ज़रूरी हेल्पलाइन</div><table>{rows}</table>", h)
        if kind == "cyber":
            tips = "".join(f"<li>{H(x)}</li>" for x in CYBER_TIPS[: max(2, min(4, int((h - 12) // 9)))])
            return self._box("fx-cyber", f"<div class='fx-h'>साइबर ठगी से सावधान</div><ul>{tips}</ul>", h)
        return ""

    def html(self, mm: float, sec: str | None = None, avoid=None) -> str:
        """इतनी (मिमी) जगह के लिए भराव; बड़ी जगह में दो डिब्बे"""
        if not self.on:
            return ""
        room = mm - 5
        if room < 18:
            return f"<div class='fx-orn' style='height:{max(6.0, room):.1f}mm'><span>✦</span></div>" if room >= 6 else ""
        out, guard = "", 0
        while room >= 18 and guard < 12:
            guard += 1
            kind = self.ORDER[self.k % len(self.ORDER)]
            self.k += 1
            if self.MIN[kind] > room:
                continue
            h = min(room if room < 2 * self.MIN[kind] + 4 else min(room, 75), 85)
            box = self.make(kind, h, sec, avoid)
            if box:
                out += box
                room -= h + 3
        if not out:
            out = f"<div class='fx-orn' style='height:{max(6.0, min(room, 20)):.1f}mm'><span>✦</span></div>"
        return out

    def rows(self, mm: float, ncol: int, extra: list | None = None) -> str:
        """खंड के अंत की बची पूरी जगह — अख़बार जैसे अलग-अलग मॉड्यूल, कोई दोहराव नहीं:
        1) "हमसे जुड़ें" (सारे QR एक पट्टी में)  2) हेल्पलाइन/साइबर/सुविचार (+ अपना विज्ञापन)
        3) "इस अंक में और…" (ख़बरें + पृष्ठ)  4) "इस अंक से" की मुख्य बातें"""
        out, step = "", 0
        while mm >= 35 and step < 6:
            h = min(mm - 8, 80)
            if step == 0:
                r = self.connect(min(h, 52)) if len(self.promos) >= 2 else self.row(h + 8, ncol, extra)
                used = min(h, 52) if len(self.promos) >= 2 else h
            elif step == 1:
                r = self.row(h + 8, ncol, extra if len(self.promos) >= 2 else None, ["help", "cyber", "saying", "pull"])
                used = h
            elif step == 2:
                hi = min(mm - 8, 110)
                self.last_h = hi
                r = self.index_box(hi, ncol)
                used = self.last_h
            else:
                r = self.row(h + 8, ncol, None, ["pull", "saying", "pull", "saying"])
                used = h
            step += 1
            if r:
                out += r
                mm -= used + 8
        return out

    def connect(self, h: float) -> str:
        """सारे QR (वेबसाइट, WhatsApp चैनल, YouTube, ख़बर भेजें, ई-पेपर) एक चौड़ी पट्टी में"""
        if not self.promos or "connect" in self.once:
            return ""
        self.once.add("connect")
        q = max(14, min(24, h - 20))
        cells = ""
        for p in self.promos[:5]:
            short = re.sub(r"^https?://(www\.)?", "", p["url"]).rstrip("/")
            cells += (f"<div class='cn'>{qr_img(p['url'], q)}<div><div class='fx-t'>{H(p.get('title', ''))}</div>"
                      f"<div class='fx-s'>{H(p.get('text', ''))}</div><div class='fx-u'>{H(short[:40])}</div></div></div>")
        self.pi = len(self.promos)  # कॉलम-भराव में अब QR दोबारा नहीं
        return (f"<div class='connect' style='height:{h:.1f}mm'><div class='cnh'>हमसे जुड़ें — ख़बरें हर पल, आपके फ़ोन पर</div>"
                f"<div class='cnr' style='grid-template-columns:repeat({min(5, len(self.promos))},1fr)'>{cells}</div></div>")

    def index_box(self, h: float, ncol: int) -> str:
        """"इस अंक में और…" — बाकी पृष्ठों की ख़बरें, पृष्ठ संख्या के साथ (पाठक लौटकर पढ़े)"""
        if "index" in self.once:
            return ""
        rows = []
        for st in self.all_st:
            pg = self.pages.get(str(st["id"]))
            if pg and st["id"] not in self.used_pull:
                hl = st["headline"] if len(st["headline"]) <= 70 else st["headline"][:68].rsplit(" ", 1)[0] + "…"
                rows.append(f"<li><span>{H(hl)}</span><b>पृ. {pg}</b></li>")
        cols = max(2, ncol - 1)
        n = min(14, int((h - 14) // 6.2) * cols)  # 14 से ज़्यादा नहीं — लंबी सूची पन्ना खा जाती है
        if len(rows) < 4 or n < 4:
            return ""
        self.once.add("index")
        h = min(h, 16 + -(-min(n, len(rows)) // cols) * 6.4)
        self.last_h = h
        return (f"<div class='fx fx-index' style='height:{h:.1f}mm'><div class='fx-h'>इस अंक में और…</div>"
                f"<ul style='columns:{max(2, ncol - 1)}'>{''.join(rows[:n])}</ul></div>")

    def row(self, mm: float, ncol: int, extra: list | None = None, kinds: list | None = None) -> str:
        """खंड के अंत की पूरी चौड़ाई: ncol डिब्बे बराबर ऊँचाई के (extra = पहले से बने डिब्बे, जैसे "विज्ञापन दें")"""
        if not self.on:
            return ""
        h = min(mm - 8, 80)
        cells = list(extra or [])
        for kind in kinds or ["promo", "help", "saying", "cyber", "pull", "promo", "saying", "pull"]:
            if len(cells) >= ncol:
                break
            if kind in ("help", "cyber") and kind in self.once:  # हेल्पलाइन/साइबर एक अंक में एक बार
                continue
            if self.MIN[kind] <= h and (b := self.make(kind, h)):
                if kind in ("help", "cyber"):
                    self.once.add(kind)
                cells.insert(len(cells) - len(extra or []), b)  # "विज्ञापन दें" आख़िर में
        if not cells:
            return ""
        return f"<div class='tailrow' style='grid-template-columns:repeat({len(cells)},1fr)'>{''.join(cells)}</div>"


def pick_ads(job: dict) -> dict:
    ads = [a for a in (job.get("ads") or []) if a.get("file")]
    f = lambda kind, place: [a for a in ads if a.get("kind") == kind and a.get("place") in (place, "both")]  # noqa: E731
    return {"front_box": f("box", "front"), "front_banner": f("banner", "front"),
            "boxes": f("box", "inside"), "banners": f("banner", "inside")}


def fill_html(ad: dict | None, house: dict | None, max_mm: float) -> str:
    """ख़ाली जगह भरने वाला विज्ञापन — ठीक उतनी ऊँचाई तक"""
    h = max(18.0, max_mm - 6)
    if ad:
        return (f"<div class='ad box fill' style='max-height:{h:.1f}mm'><span class='adl'>विज्ञापन</span>"
                + (f"<a href='{H(ad['link'])}'>" if ad.get("link") else "")
                + f"<img src='{H(ad['file'])}' style='max-height:{h - 4:.1f}mm;object-fit:contain'>"
                + ("</a>" if ad.get("link") else "") + "</div>")
    hh = min(h, 70)
    if hh < 38:
        return house_html(house or {}, compact=True).replace("class='ad house box compact'", f"class='ad house box compact fill' style='height:{hh:.1f}mm'")
    return house_html(house or {}).replace("class='ad house box'", f"class='ad house box fill' style='height:{hh:.1f}mm'")


def tail_row(boxes: list, house: dict | None, mm: float, ncol: int) -> str:
    """खंड के आख़िरी पृष्ठ की बची जगह: बॉक्स विज्ञापनों की पंक्ति, या 'यहाँ विज्ञापन दें'"""
    h = min(mm - 8, 85)
    if boxes:
        cells = "".join(f"<div class='ad box' style='height:{h:.1f}mm'><span class='adl'>विज्ञापन</span>"
                        + (f"<a href='{H(a['link'])}'>" if a.get("link") else "")
                        + f"<img src='{H(a['file'])}' style='height:{h - 4:.1f}mm;object-fit:contain'>"
                        + ("</a>" if a.get("link") else "") + "</div>" for a in boxes[:ncol])
        return f"<div class='tailrow' style='grid-template-columns:repeat({min(ncol, len(boxes))},1fr)'>{cells}</div>"
    return house_html(house or {}, "banner").replace("class='ad house banner'", f"class='ad house banner' style='height:{min(h, 60):.1f}mm'")


def banner_mm(ad: dict, job: dict) -> float:
    w = 277 if str(job.get("page_size", "A4")).upper() == "A3" else 190
    return min(70.0, w * float(ad.get("ratio") or 0.25)) + 9


def build_html(job: dict, imgs: dict, pages: dict, total: int | None, fills: dict | None = None,
               tails: dict | None = None, conts: set | None = None, lead_kept: int | None = None) -> str:
    stories = job["stories"]
    ip = job.get("imprint") or {}
    brand = job.get("brand") or {}
    sec_names = {**SECTION_NAMES, **(job.get("section_names") or {})}
    for st in stories:
        st["img"] = imgs.get(str(st["id"]))
        m = (job.get("_imgmeta") or {}).get(str(st["id"])) or {}
        st["img_f"] = m.get("f", "")
        st["img_ratio"] = m.get("ratio", 1.5)
        # स्थान: बॉट से (ज़िला / ख़बर का प्रकार); पुराने बॉट से न आए तो ज़िला या खंड का नाम
        st["place"] = (st.get("place") or st.get("district") or
                       ("राष्ट्रीय" if section_of(st) == "n" else sec_names.get(section_of(st), ""))).strip()
        st["credit_name"] = (job.get("credit") or "").strip()
        st["date_short"] = job.get("date_short", "")
        st["caption"] = st.get("caption") or (st["headline"][:70] + (f" (फ़ोटो: {st['source']})" if st.get("source") else ""))
    # मुखपृष्ठ की प्रमुख ख़बर: प्राथमिकता वाली + फ़ोटो वाली पहले
    def lead_score(s):  # अहम + फ़ोटो वाली (चौड़ी फ़ोटो सबसे अच्छी) — बिना फ़ोटो का मुखपृष्ठ फीका लगता है
        r = float(s.get("img_ratio") or 1.5)
        return (s.get("priority") or 0) + ((6 + (2 if r >= 1.2 else 0)) if s.get("img") else 0)
    order = sorted(stories, key=lambda s: (-lead_score(s), -(s.get("priority") or 0)))
    lead = order[0]
    briefs = [s for s in order[1:] if s.get("summary")][:6]

    # वर्ष/अंक/पृष्ठ पट्टी
    pg_txt = f"पृष्ठ {total}" if total else ""
    rib_l = " • ".join(x for x in [job.get("volume_text", ""), job.get("place", "")] if x)
    rib_r = " • ".join(x for x in [pg_txt, ip.get("price", "")] if x)
    logo = f"<img class='logo' src='{H(job['logo_file'])}'>" if job.get("logo_file") else ""
    mast_name = (f"<div class='name img'><img class='mastimg' src='{H(job['mast_file'])}' alt='{H(job.get('name', ''))}'></div>"
                 if job.get("mast_file") else f"<div class='name'>{H(job.get('name', ''))}</div>")
    ear = ""
    if job.get("ear"):
        ear = f"<div class='ear'>{job['ear']}</div>"
    mast = f"""
<div class='mast'>
  <div class='topline'><span>{H(ip.get('rni_label', 'RNI'))} : {H(ip.get('rni', '—'))}</span><span>{H(job.get('edition_label', ''))}</span><span>{H(brand.get('site', ''))}</span></div>
  {logo}{ear}
  {mast_name}
  <div class='tag'>{H(job.get('tagline', ''))}</div>
</div>
<div class='ribbon'><span>{H(rib_l)}</span><span>{H(job.get('weekday', ''))}, {H(job.get('date', ''))}</span><span>{H(rib_r)}</span></div>
<div class='edition'><span>{H(job.get('period_text', ''))}</span><span>कुल ख़बरें: {len(stories)}</span></div>"""

    # इस अंक में (पृष्ठ संख्या दूसरे दौर में)
    idx = ""
    budget = 13 if job.get("page_size", "A4") != "A3" else 22  # मुखपृष्ठ पर जगह के हिसाब से
    for key in SECTION_KEYS:
        lst = [s for s in stories if section_of(s) == key and s is not lead]
        if not lst:
            continue
        idx += f"<div class='ix-sec'>{H(sec_names[key])}</div>"
        for s in lst[:max(1, min(6, budget))]:
            budget -= 1
            p = pages.get(str(s["id"]))
            hl = s['headline'] if len(s['headline']) <= 58 else s['headline'][:56].rsplit(' ', 1)[0] + '…'
            idx += f"<div class='ix'><span>{H(hl)}</span><span class='pg'>{'पृ. ' + str(p) if p else ''}</span></div>"
    lr = float(lead.get("img_ratio") or 1.5)
    lead_style = "object-fit:contain;background:var(--soft)" if lr < 0.9 else ""  # बहुत खड़ी फ़ोटो: पूरी दिखे
    lead_fig = f"<figure><img src='{H(lead['img'])}' style='{lead_style}' data-f='{'' if lr < 0.9 else lead.get('img_f', '')}'><figcaption>{H(lead['caption'])}</figcaption></figure>" if lead.get("img") else ""
    body, n = [], 0
    for b in lead.get("body") or []:
        if n > 4000 and body:
            break
        body.append(b)
        n += len(b)
    body = first_paras(lead, body)
    # मुख्य ख़बर अंदर के पृष्ठ पर दोबारा पूरी (फ़ोटो सहित) नहीं छपती — जो पैराग्राफ़ मुखपृष्ठ पर नहीं आए, सिर्फ़ वे "शेष" बनकर
    all_paras = [b for b in (lead.get("body") or []) if str(b).strip()]
    kept = len(body) if lead_kept is None else min(lead_kept, len(body))
    rest = all_paras[kept:]
    lead_cont = None
    if rest:
        lead_cont = {**lead, "body": rest, "img": None, "highlights": [], "summary": "", "date_short": "", "credit_name": "", "place": "",
                     "kicker": "मुखपृष्ठ से आगे", "cont": True}
    lp = pages.get(str(lead["id"]))
    url_txt = H(short_link(lead))
    if lead_cont:
        lead_more = f"<p class='more'>शेष {'पृष्ठ ' + str(lp) if lp and lp > 1 else 'अंदर के पृष्ठ'} पर • पूरी ख़बर: {url_txt}</p>"
    else:
        lead_more = f"<p class='more'>पूरी ख़बर: {url_txt}</p>"
    lead_hl = ("<div class='lhl'><b>मुख्य बातें</b><ul>" + "".join(f"<li>{H(x)}</li>" for x in (lead.get("highlights") or [])[:3]) + "</ul></div>"
               if (job.get("fillers") or {}).get("on") and lead.get("highlights") else "")
    fx = Fillers(job, pages, lead["id"])
    ads = pick_ads(job)
    house = job.get("house_ad")
    front_box = ("<div class='sidead'>" + ad_html(ads["front_box"][0], "box") + "</div>") if ads["front_box"] else (
        "<div class='sidead'>" + house_html(house) + "</div>" if house else "")
    front_banner = ("<div class='frontad'>" + ad_html(ads["front_banner"][0], "banner") + "</div>") if ads["front_banner"] else ""
    front = f"""
<section class='front'>{mast}
 <div class='grid'>
  <div class='lead'><span class='mk'>QQL{lead['id']}QQ</span>
    <h1>{H(lead['headline'])}</h1><p class='deck'>{H(lead.get('summary') or '')}</p>{lead_fig}
    <div class='txt'>{''.join(body)}{lead_more}{lead_hl}</div>
  </div>
  <div class='side'><h3>इस अंक में</h3>{idx}{front_box}</div>
 </div>
 {brief_block(briefs, pages)}{front_banner}
</section>"""

    # खंड
    secs = ""
    last_key = None
    box_i = ban_i = 0
    used_ads = {f["ad"].get("id") for f in (fills or {}).values() if f.get("ad")}
    slogo = f"<img class='slogo' src='{H(job['logo_file'])}'>" if job.get("logo_file") else ""
    prev_key = None
    prev_tail = ""
    for key in SECTION_KEYS:
        lst = [s for s in stories if section_of(s) == key and s is not lead]
        cont_here = lead_cont if lead_cont and section_of(lead) == key else None
        if not lst and not cont_here:
            continue
        last_key = key
        sec_mark = f"<span class='mk'>QQS{key}QQ</span>"
        lst.sort(key=lambda s: (-(s.get("priority") or 0), 0 if s.get("img") else 1))
        compact = job.get("story_len", "compact") != "full"
        A3 = str(job.get("page_size")).upper() == "A3"
        if lst:
            top, rest = lst[0], lst[1:]
            # खंड की मुख्य ख़बर: पूरी चौड़ाई का शीर्षक/फ़ोटो, पाठ ~250 शब्द तक (बाकी वेबसाइट पर)
            # पिछले खंड के पृष्ठ पर ही शुरू हो रहा खंड: मुख्य ख़बर भी कॉलम में (पूरी चौड़ाई का शीर्षक/फ़ोटो बीच से न टूटे)
            joins = prev_key is not None and prev_key in (conts or set())
            inner = story_html(top, "big" if joins else "top", ((1200 if A3 else 950) if joins else (1900 if A3 else 1450)) if compact else 0)
        else:
            rest = []
            inner = ""
        # संक्षिप्त ढंग: फ़ोटो वाली या अहम ख़बरें पूरी "ख़बर" (छोटी), बाकी "संक्षेप में" के डिब्बे में 2-3 वाक्य
        briefs_here = []
        if compact:
            full, briefs_here = [], []
            for i, s in enumerate(rest):
                (full if (s.get("img") or (s.get("priority") or 0) >= 10 or i < 2) else briefs_here).append(s)
            if len(briefs_here) < 2:  # एक-दो ही हों तो डिब्बा अटपटा — पूरी ख़बर ही रहने दें
                full, briefs_here = rest, []
            rest = full
        if cont_here:  # मुखपृष्ठ की ख़बर का शेष — खंड में सबसे ऊपर (या मुख्य ख़बर के ठीक बाद)
            inner += story_html(cont_here, "cont")
        for s in rest:
            sid = str(s["id"])
            if fills and sid in fills:  # पिछली बार यहाँ कॉलम के नीचे जगह छूटी थी — वहीं विज्ञापन या संपादकीय भराव
                fl = fills[sid]
                inner += fx.html(fl["mm"], key, s["id"]) if fl.get("ed") else fill_html(fl.get("ad"), house, fl["mm"])
            big = (s.get("priority") or 0) >= 10
            inner += story_html(s, "big" if big else "", ((1200 if A3 else 950) if big else (800 if A3 else 650)) if compact else 0)
        if briefs_here:
            inner += sec_briefs(briefs_here, sec_names[key])
        # पिछले खंड के आख़िरी पृष्ठ पर आधे से ज़्यादा जगह बची थी → यह खंड वहीं से शुरू (नया पृष्ठ नहीं)
        cont = prev_key is not None and (conts or set()) and prev_key in (conts or set())
        if cont:
            secs = secs.replace("<!--TAIL-->", "")
        else:
            secs = secs.replace("<!--TAIL-->", prev_tail)
        prev_tail = ""
        if tails is not None and key not in (conts or set()):  # दूसरा दौर: खंड के अंत की जगह के हिसाब से बैनर और बाकी विज्ञापन (अगला खंड यहीं से शुरू हो तो नहीं)
            left = float(tails.get(key, 0))
            unused = [a for a in ads["boxes"] if a.get("id") not in used_ads]
            ban = None
            if ads["banners"] and ban_i < 2 * len(ads["banners"]):  # एक ही विज्ञापन हर खंड में नहीं — अंक में अधिकतम दो बार
                ban = ads["banners"][ban_i % len(ads["banners"])]
                ban_i += 1
            if ban:
                if left >= banner_mm(ban, job):
                    inner += ad_html(ban, "banner")
                    left -= banner_mm(ban, job)
                else:  # अंत में जगह नहीं: मुख्य ख़बर के बाद (अकेला बैनर नए पृष्ठ पर न जाए)
                    cut = inner.find("</article>") + len("</article>")
                    inner = inner[:cut] + ad_html(ban, "banner") + inner[cut:]
            if left >= 35 and fx.on and not (unused or ads["boxes"]):  # विज्ञापन नहीं: संपादकीय डिब्बों की पंक्ति (+ "विज्ञापन दें" एक डिब्बा)
                ncol = 4 if str(job.get("page_size")).upper() == "A3" else 3
                hh = min(left - 8, 80)
                extra = [house_html(house, compact=hh < 38).replace("<div class='ad house box", f"<div style='height:{hh:.1f}mm;margin:0' class='ad house box", 1)] if house else []
                prev_tail = fx.rows(left, ncol, extra)
                inner += "<!--TAIL-->" if prev_tail else ""
            elif 14 <= left < 35 and fx.on and not unused and not house:
                prev_tail = f"<div class='fx-orn' style='column-span:all;height:{min(left - 6, 12):.1f}mm'><span>✦</span></div>"
                inner += "<!--TAIL-->"
            elif left >= 35 and (unused or ads["boxes"] or house):
                pool = unused or ads["boxes"]
                # अगला खंड इसी पृष्ठ पर आ गया तो यह भराव नहीं लगेगा (ऊपर <!--TAIL--> हटता है)
                prev_tail = tail_row(pool, house, left, 4 if str(job.get("page_size")).upper() == "A3" else 3)
                inner += "<!--TAIL-->"
                used_ads.update(a.get("id") for a in pool[:4])
            elif left >= 24 and house and not unused:  # थोड़ी जगह: पतली पट्टी
                prev_tail = house_html(house, "banner", compact=True).replace(
                    "class='ad house banner compact'", f"class='ad house banner compact' style='height:{left - 6:.1f}mm'")
                inner += "<!--TAIL-->"
            elif unused:
                inner += ad_html(unused[box_i % len(unused)], "box")
                box_i += 1
        prev_key = key
        secs += (f"<section class='sec{' cont' if cont else ''}' data-k='{key}'><div class='sechead'>{sec_mark}<span class='t'>{H(sec_names[key])}</span>"
                 f"<span class='d'>{slogo}{H(job.get('name', ''))} • {H(job.get('date', ''))}</span></div>{inner}</section>")
    # असली सामग्री का अंत (इसके बाद सिर्फ़ भराव) — इससे पता चलता है कि भराव नया पृष्ठ तो नहीं बना रहा
    secs = secs.replace("<!--TAIL-->", ("<span class='mk'>QQ999998QQ</span>" + prev_tail) if prev_tail else "")
    if last_key:
        secs = secs[: secs.rfind("</section>")] + imprint_html(job) + "</section>"
    else:
        secs = f"<section class='sec'>{imprint_html(job)}</section>"
    return (f"<!doctype html><html lang='hi'><head><meta charset='utf-8'><style>{css(job)}</style></head>"
            f"<body>{front}{secs}</body></html>")


def sec_briefs(lst: list[dict], name: str) -> str:
    """खंड के अंदर "संक्षेप में" — हर ख़बर: जगह, शीर्षक, 2-3 वाक्य, पूरी ख़बर का पता"""
    out = ""
    for s in lst:
        body = " ".join(str(b) for b in (s.get("body") or []))
        txt = s.get("summary") or body
        if len(txt) > 300:  # वाक्य पर काटें
            cut = max(txt.rfind("।", 0, 300), txt.rfind(".", 0, 300))
            txt = txt[: cut + 1] if cut > 120 else txt[:290].rsplit(" ", 1)[0] + "…"
        place = s.get("place") or s.get("district") or ""
        url = short_link(s)
        out += (f"<div class='bf'><span class='mk'>QQ{s['id']}QQ</span><h4>{H(s['headline'])}</h4>"
                f"<p>{f'<b>{H(place)}।</b> ' if place else ''}{H(txt)}</p>"
                + (f"<div class='more'>पूरी ख़बर: {H(url)}</div>" if url else "") + "</div>")
    return f"<div class='sbriefs'><div class='sbh'>संक्षेप में</div>{out}</div>"


def brief_block(briefs: list[dict], pages: dict) -> str:
    if not briefs:
        return ""
    out = ""
    for s in briefs:
        p = pages.get(str(s["id"]))
        out += (f"<article class='story brief'><h2>{H(s['headline'])}</h2><p>{H(s.get('summary') or '')}"
                f"{f' <b>(पृष्ठ {p})</b>' if p else ''}</p></article>")
    return f"<div class='briefs'><h3>संक्षेप में</h3><div class='row'>{out}</div></div>"


def imprint_html(job: dict) -> str:
    ip = job.get("imprint") or {}
    brand = job.get("brand") or {}
    rows = []
    lead = ip.get("statement") or ""
    if not lead and (ip.get("owner") or ip.get("publisher")):
        who = ip.get("owner") or ip.get("publisher")
        lead = (f"स्वामी, प्रकाशक एवं मुद्रक {who} द्वारा"
                + (f" {ip['press']} से मुद्रित एवं" if ip.get("press") else "")
                + (f" {ip['address']} से प्रकाशित।" if ip.get("address") else " प्रकाशित।"))
    if lead:
        rows.append(H(lead))
    if ip.get("editor"):
        rows.append(f"<b>संपादक:</b> {H(ip['editor'])}" + (" (पीआरबी अधिनियम के अंतर्गत समाचारों के चयन हेतु उत्तरदायी)" if ip.get("prb_note", True) else ""))
    if ip.get("rni"):
        rows.append(f"<b>{H(ip.get('rni_label', 'RNI'))}:</b> {H(ip['rni'])}")
    contact = " • ".join(x for x in [ip.get("phone", ""), ip.get("email", ""), brand.get("site", "")] if x)
    if contact:
        rows.append(f"<b>संपर्क:</b> {H(contact)}")
    if ip.get("jurisdiction"):
        rows.append(H(ip["jurisdiction"]))
    if ip.get("extra"):
        rows.append(H(ip["extra"]))
    rows.append("यह ई-संस्करण वेबसाइट पर प्रकाशित ख़बरों का संकलन है; पूरी और ताज़ा ख़बरें वेबसाइट पर पढ़ें।")
    il = f"<img class='ilogo' src='{H(job['logo_file'])}'>" if job.get("logo_file") else ""
    return (f"<div class='imprint'>{il}<span class='name'>{H(job.get('name', ''))}</span> — "
            + " &nbsp;|&nbsp; ".join(rows) + "</div>")


def footer_template(job: dict, font_b64: str, logo_b64: str = "") -> str:
    """हर पृष्ठ के नीचे: (लोगो) नाम • दिनांक • पृष्ठ X/Y (फ़ॉन्ट साथ में, ताकि हिंदी सही दिखे)"""
    lg = f"<img src='data:image/png;base64,{logo_b64}' style='height:13px;vertical-align:middle;margin-right:4px'>" if logo_b64 else ""
    return (f"<style>@font-face{{font-family:'NBFoot';src:url(data:font/ttf;base64,{font_b64});}}"
            f".f{{font-family:'NBFoot','Martel';font-size:8px;width:100%;margin:0 10mm;display:flex;justify-content:space-between;"
            f"border-top:1px solid #333;padding-top:2px;color:#222}}</style>"
            f"<div class='f'><span>{lg}{H(job.get('name', ''))} • {H(job.get('date', ''))}</span>"
            f"<span>{H((job.get('brand') or {}).get('site', ''))}</span>"
            f"<span>पृष्ठ <span class='pageNumber'></span>/<span class='totalPages'></span></span></div>")


# मुखपृष्ठ एक ही पृष्ठ में आए: जगह कम हो तो पहले "संक्षेप में" की आख़िरी ख़बर, फिर मुख्य ख़बर का आख़िरी
# पैराग्राफ़, फिर "इस अंक में" की आख़िरी पंक्ति हटाते जाएँ (बीच से कटा वाक्य कभी नहीं)
# हर फ़ोटो: खाँचे के असली आकार के हिसाब से वह हिस्सा दिखाएँ जिसमें ज़्यादा चेहरे सिर समेत पूरे आएँ (focal.best_offset जैसा)
SMART_CROP = """
() => {
  for (const img of document.querySelectorAll('img[data-f]')) {
    const iw = img.naturalWidth, ih = img.naturalHeight, bw = img.clientWidth, bh = img.clientHeight;
    if (!iw || !ih || !bw || !bh) continue;
    const r = Math.max(bw / iw, bh / ih), sw = iw * r, sh = ih * r, ox = Math.max(0, sw - bw), oy = Math.max(0, sh - bh);
    if (ox < 2 && oy < 2) continue;
    const F = (img.dataset.f || '').split(';').filter(Boolean).map(s => s.split(',').map(Number));
    let best = [ox / 2, oy * 0.30];
    if (F.length) {
      const B = F.map(([x, y, w, h, s]) => [(x - w * .15) * sw, (y - h * .6) * sh, (x + w * 1.15) * sw, (y + h * 1.15) * sh, w * h * s]);
      const big = Math.max(...B.map(b => b[4])), wt = B.reduce((a, b) => a + b[4], 0);
      const cx = B.reduce((a, b) => a + (b[0] + b[2]) / 2 * b[4], 0) / wt, cy = B.reduce((a, b) => a + (b[1] + b[3]) / 2 * b[4], 0) / wt;
      let bs = -1, bd = -Infinity;
      for (let i = 0; i <= (ox ? 40 : 0); i++) for (let j = 0; j <= (oy ? 40 : 0); j++) {
        const dx = ox * i / 40, dy = oy * j / 40;
        let sc = 0;
        for (const [x0, y0, x1, y1, a] of B) if (x0 >= dx - 1 && x1 <= dx + bw + 1 && y0 >= dy - 1 && y1 <= dy + bh + 1) sc += a >= big * .3 ? a / big : a / big * .3;
        const d = -Math.abs(dx + bw / 2 - cx) - Math.abs(dy + bh / 2 - cy);
        if (sc > bs || (sc === bs && d > bd)) { bs = sc; bd = d; best = [dx, dy]; }
      }
      if (bs === 0) { const b = B.reduce((m, b) => b[4] > m[4] ? b : m); best = [Math.min(Math.max(0, (b[0] + b[2]) / 2 - bw / 2), ox), Math.min(Math.max(0, b[1] - bh * .1), oy)]; }
    }
    img.style.objectPosition = (ox ? best[0] / ox * 100 : 50).toFixed(1) + '% ' + (oy ? best[1] / oy * 100 : 50).toFixed(1) + '%';
  }
}
"""

FIT_FRONT = """
() => {
  const f = document.querySelector('.front'); if (!f) return;
  const over = el => !!el && (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1);
  for (let i = 0; i < 120; i++) {
    const L = f.querySelector('.lead'), T = f.querySelector('.lead .txt'), S = f.querySelector('.side');
    const leadOver = over(L) || over(T), sideOver = over(S), anyOver = leadOver || sideOver || over(f);
    if (!anyOver) break;
    const lh = f.querySelector('.lead .lhl');
    if (leadOver && lh) { lh.remove(); continue; }                             // पहले "मुख्य बातें" का डिब्बा
    const b = f.querySelectorAll('.briefs article');
    const ps = f.querySelectorAll('.lead .txt p:not(.more)');
    const img = f.querySelector('.lead figure img');
    const ix = S ? S.querySelectorAll('.ix') : [];
    const sa = f.querySelector('.sidead'), fa = f.querySelector('.frontad');
    const dropBrief = () => { b[b.length - 1].remove(); if (b.length === 1) f.querySelector('.briefs').remove(); };
    if (leadOver && ps.length > 3) { ps[ps.length - 1].remove(); continue; }   // मुख्य ख़बर के 3 पैराग्राफ़ तक
    if (b.length > 3) { dropBrief(); continue; }                               // संक्षेप में: 3 तक
    if (leadOver && img && !img.dataset.small) { img.dataset.small = 1; img.style.height = '52mm'; continue; }
    if (b.length) { dropBrief(); continue; }                                   // फिर संक्षेप पूरा
    if (sideOver && ix.length > 4) { ix[ix.length - 1].remove(); continue; }   // इस अंक में: 4 तक
    if (sideOver && sa) { sa.remove(); continue; }                             // फिर बगल का विज्ञापन
    if (sideOver && ix.length) { ix[ix.length - 1].remove(); continue; }
    if (leadOver && ps.length > 1) { ps[ps.length - 1].remove(); continue; }
    if (fa) { fa.remove(); continue; }
    break;
  }
  f.querySelectorAll('.ix-sec').forEach(h => { const n = h.nextElementSibling; if (!n || !n.classList.contains('ix')) h.remove(); });
  return f.querySelectorAll('.lead .txt p:not(.more)').length;   // मुखपृष्ठ पर बचे मुख्य ख़बर के पैराग्राफ़ (शेष अंदर)
}
"""


def pdf_font_problem(pdf: bytes) -> str:
    """PDF में हमारे फ़ॉन्ट (Martel/Rozha) सच में लगे हों — वरना हिंदी की जगह बॉक्स आते हैं"""
    from pypdf import PdfReader
    names = set()
    try:
        for pg in PdfReader(io.BytesIO(pdf)).pages[:3]:
            fonts = (pg.get("/Resources") or {}).get("/Font") or {}
            for ref in fonts.values():
                names.add(str(ref.get_object().get("/BaseFont", "")))
    except Exception:  # noqa: BLE001
        return ""
    need = [n for n in ("Martel", "RozhaOne") if not any(n in x for x in names)]
    return ", ".join(need)


def find_gaps(pdf: bytes, job: dict, min_mm: float = 24) -> dict:
    """कॉलमों के नीचे छूटी ख़ाली जगह: [{before: story_id, mm}] — अगली ख़बर (जो जगह न होने से आगे गई) से पहले"""
    import pypdfium2 as pdfium
    a3 = str(job.get("page_size", "A4")).upper() == "A3"
    ncol = 4 if a3 else 3
    mm = 72 / 25.4
    out = []
    doc = pdfium.PdfDocument(pdf)
    W, Hh = doc[0].get_size()
    left, right, top, bottom = 10 * mm, W - 10 * mm, 11 * mm, Hh - 14 * mm
    gap = 5 * mm
    colw = (right - left - gap * (ncol - 1)) / ncol
    cols = [(left + c * (colw + gap), left + c * (colw + gap) + colw) for c in range(ncol)]
    info = []  # हर पृष्ठ: [(कॉलम का ख़ाली मिमी, ऊपर से शुरू होने वाली ख़बर)]
    sec_start: dict[str, int] = {}
    for pi in range(len(doc)):
        page = doc[pi]
        img = page.render(scale=1).to_pil().convert("L")
        px = img.load()
        tp = page.get_textpage()
        txt = tp.get_text_range(0, tp.count_chars())
        marks = []
        for m in re.finditer(r"QQ(S?[a-z]?\d*)QQ", txt):
            l, b, r_, t = tp.get_charbox(m.start())
            marks.append((m.group(1), l, Hh - t))
        # पूरी चौड़ाई वाले हिस्से (शीर्षक/फ़ोटो/बैनर) कहाँ तक: कॉलमों के बीच की ख़ाली पट्टी में गहरी स्याही
        span_bottom = int(top)
        gutters = [int(cols[c][1] + 2) for c in range(ncol - 1)] + [int(cols[c + 1][0] - 2) for c in range(ncol - 1)]
        for y in range(int(top), int(bottom)):
            if any(px[x, y] < 120 for x in gutters):
                span_bottom = y
        row = []
        for x0, x1 in cols:
            last = int(top)
            for y in range(int(bottom), int(top), -1):
                # कम से कम 3 बिंदु स्याही — अकेला निशान/बिंदु "भरा कॉलम" न माना जाए
                if sum(1 for x in range(int(x0) + 3, int(x1) - 3, 2) if px[x, y] < 200) >= 3:
                    last = y
                    break
            col_top = next((y for y in range(span_bottom + 1, int(bottom))
                            if any(px[x, y] < 200 for x in range(int(x0) + 3, int(x1) - 3, 2))), int(bottom))
            in_col = sorted((my, k) for k, mx, my in marks if x0 - 4 <= mx <= x1 and not k.startswith("S") and my >= span_bottom - 8)
            first_story = in_col[0][1] if in_col and in_col[0][0] <= col_top + 14 * mm else None
            row.append(((bottom - last) / mm, first_story))
        info.append(row)
        for k, mx, my in marks:
            if k.startswith("S"):
                sec_start.setdefault(k[1:], pi)
    # हर खंड का आख़िरी पृष्ठ और उस पर बची जगह (बराबर बँटे कॉलमों के नीचे)
    order = sorted(sec_start.items(), key=lambda kv: kv[1])
    sec_last = {}
    for i, (k, st) in enumerate(order):
        sec_last[k] = (order[i + 1][1] - 1) if i + 1 < len(order) else len(info) - 1
    tails = {k: round(min(g for g, _ in info[lp]), 1) for k, lp in sec_last.items() if lp < len(info)}
    last_pages = set(sec_last.values())
    for pi, row in enumerate(info):
        if pi == 0 or pi in last_pages:
            continue  # मुखपृष्ठ और खंडों के आख़िरी पृष्ठ (उन्हें अलग से भरते हैं)
        gs = [g for g, _ in row]
        if min(gs) > 15 and max(gs) - min(gs) < 10:
            continue  # खंड का आख़िरी (बराबर बँटा) पृष्ठ
        for c, (g, _) in enumerate(row):
            if g < min_mm:
                continue
            nxt = row[c + 1][1] if c + 1 < len(row) else (info[pi + 1][0][1] if pi + 1 < len(info) else None)
            if nxt:
                out.append({"before": nxt, "mm": round(g, 1)})
    return {"gaps": out, "tails": tails}


def find_pages(pdf: bytes) -> tuple[dict, int]:
    """हर ख़बर किस पृष्ठ पर छपी (छिपे QQidQQ निशानों से)"""
    from pypdf import PdfReader
    r = PdfReader(io.BytesIO(pdf))
    pages: dict[str, int] = {}
    for i, p in enumerate(r.pages, 1):
        try:
            t = p.extract_text() or ""
        except Exception:  # noqa: BLE001
            continue
        for m in re.finditer(r"QQ(\d+)QQ", t):
            pages.setdefault(m.group(1), i)
    return pages, len(r.pages)


def front_thumb(pdf_path: str, out_jpg: str, width: int = 900) -> None:
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf_path)
    page = doc[0]
    scale = width / page.get_width()
    img = page.render(scale=scale).to_pil().convert("RGB")
    img.save(out_jpg, quality=82)


def install_system_fonts() -> None:
    """फ़ॉन्ट सिस्टम में भी डालें: पृष्ठ के नीचे की पट्टी (footer) सिर्फ़ सिस्टम-फ़ॉन्ट से छपती है"""
    import shutil
    import subprocess
    dst = Path.home() / ".local" / "share" / "fonts" / "newsbot"
    dst.mkdir(parents=True, exist_ok=True)
    changed = False
    for f in EP_FONTS:
        src, out = FONT_DIR / f, dst / f
        if src.exists() and (not out.exists() or out.stat().st_size != src.stat().st_size):
            shutil.copyfile(src, out)
            changed = True
    if changed and shutil.which("fc-cache"):
        subprocess.run(["fc-cache", "-f", str(dst)], check=False, capture_output=True)


def launch_browser(pw):
    """GitHub runner पर Google Chrome पहले से होता है; न मिले तो Playwright का Chromium (एक बार डाउनलोड)"""
    try:
        return pw.chromium.launch(channel="chrome")
    except Exception:  # noqa: BLE001
        pass
    try:
        return pw.chromium.launch()
    except Exception:  # noqa: BLE001
        import subprocess
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
        return pw.chromium.launch()


def render_epaper(job: dict, out_pdf: str, image_paths: dict, logo_path: str | None = None,
                  thumb_jpg: str | None = None, mast_path: str | None = None) -> int:
    """image_paths: {story_id: local file} — लौटाता है पृष्ठ संख्या"""
    from playwright.sync_api import sync_playwright

    ensure_ep_fonts()
    install_system_fonts()
    n0 = len(job.get("stories") or [])
    job["stories"] = dedupe_stories(job.get("stories") or [])
    if len(job["stories"]) < n0:
        print(f"ई-पेपर: {n0 - len(job['stories'])} दोहराई ख़बरें हटाईं", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / "fonts").mkdir()
        for f in EP_FONTS:
            (t / "fonts" / f).write_bytes((FONT_DIR / f).read_bytes())
        imgs = {}
        meta = {}
        for sid, p in drop_shared_images(image_paths).items():
            name = prep_image(p, t / f"img{sid}.jpg")
            if name:
                imgs[sid] = name
                try:  # चेहरे कहाँ हैं — काटते समय सिर न कटे; फ़ोटो का अनुपात — लंबी फ़ोटो को चौड़ा न काटें
                    with Image.open(t / name) as im_:
                        meta[sid] = {"f": faces_attr(str(t / name)), "ratio": im_.width / max(1, im_.height)}
                except Exception:  # noqa: BLE001
                    meta[sid] = {"f": "", "ratio": 1.5}
        job["_imgmeta"] = meta
        for k, ad in enumerate(job.get("ads") or []):
            name = prep_image(ad.get("path", ""), t / f"ad{k}.jpg", 1600) if ad.get("path") else None
            ad["file"] = name
            if name:
                with Image.open(t / name) as im_:
                    ad["ratio"] = im_.height / max(1, im_.width)
        logo_b64 = ""
        if logo_path:
            try:
                lg = Image.open(logo_path)
                lg.load()
                lg = lg.convert("RGBA")
                lg.thumbnail((600, 300))
                lg.save(t / "logo.png")
                job = dict(job, logo_file="logo.png")
                small = lg.copy()
                small.thumbnail((160, 44))
                buf = io.BytesIO()
                small.save(buf, "PNG")
                logo_b64 = base64.b64encode(buf.getvalue()).decode()
            except Exception:  # noqa: BLE001
                pass
        if mast_path:  # मास्टहेड का डिज़ाइन किया हुआ लोगो (नाम की जगह)
            try:
                mi = Image.open(mast_path)
                mi.load()
                mi = mi.convert("RGBA")
                mi.thumbnail((2400, 600))
                mi.save(t / "mast.png")
                job = dict(job, mast_file="mast.png")
            except Exception:  # noqa: BLE001
                pass
        fb64 = base64.b64encode((FONT_DIR / "body-400.ttf").read_bytes()).decode()
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            page = browser.new_page()
            pages: dict = {}
            total = None
            fills: dict | None = None
            tails: dict | None = None
            pdf = b""
            ads = pick_ads(job)
            conts: set = set()
            lead_kept: int | None = None
            for rnd in range(7):  # 1: लेआउट; 2: ख़ाली जगह में विज्ञापन + पृष्ठ संख्या; आगे: खंड जोड़ना/पृष्ठ संख्या
                (t / "index.html").write_text(build_html(job, imgs, pages, total, fills, tails, conts, lead_kept), encoding="utf-8")
                page.goto((t / "index.html").as_uri())
                page.evaluate("document.fonts.ready")
                bad = page.evaluate("async () => { await document.fonts.ready; return [...document.fonts].filter(f => f.status === 'error').map(f => f.family) }")
                ok = page.evaluate("""() => document.fonts.check("16px 'NBBody'", 'हिंदी') && document.fonts.check("16px 'NBMast'", 'हिंदी')""")
                if bad or not ok:
                    raise RuntimeError(f"हिंदी फ़ॉन्ट लोड नहीं हुआ ({', '.join(bad) or 'NBBody/NBMast'}) — PDF नहीं भेजी")
                page.wait_for_load_state("networkidle")
                page.emulate_media(media="print")
                page.set_viewport_size({"width": 718 if job.get("page_size", "A4") != "A3" else 1047, "height": 1123})
                kept_now = page.evaluate(FIT_FRONT)
                page.evaluate(SMART_CROP)
                kept_changed = False
                if isinstance(kept_now, int) and kept_now != lead_kept and rnd < 5:
                    # मुखपृष्ठ पर कितने पैराग्राफ़ आए, अब पता है — उसी हिसाब से अंदर का "शेष" बनाकर दोबारा
                    first = lead_kept is None
                    lead_kept = kept_now
                    kept_changed = True
                    if first:
                        continue
                pdf = page.pdf(prefer_css_page_size=True, print_background=True, display_header_footer=True,
                               header_template="<span></span>", footer_template=footer_template(job, fb64, logo_b64),
                               margin={"top": "11mm", "bottom": "14mm", "left": "10mm", "right": "10mm"})
                new_pages, total = find_pages(pdf)
                if fills is None:
                    fills = {}
                    fon = bool((job.get("fillers") or {}).get("on"))
                    found = find_gaps(pdf, job, 12 if fon else 24)
                    tails = found["tails"]
                    print(f"  ई-पेपर: {len(found['gaps'])} कॉलमों में ख़ाली जगह मिली "
                          f"({', '.join(str(g['mm']) for g in found['gaps'][:12])} मिमी); खंड-अंत की जगह: {tails}; "
                          f"विज्ञापन: {len(ads['boxes'])} बॉक्स, {len(ads['banners'])} बैनर, अपना: {'हाँ' if job.get('house_ad') else 'नहीं'}", flush=True)
                    k, house_left = 0, 2  # "विज्ञापन दें" बार-बार न दिखे — बाकी जगह संपादकीय भराव
                    for g in found["gaps"]:
                        if g["mm"] >= 24 and ads["boxes"]:
                            fills[g["before"]] = {"mm": g["mm"], "ad": ads["boxes"][k % len(ads["boxes"])]}
                            k += 1
                        elif g["mm"] >= 24 and job.get("house_ad") and (house_left > 0 or not fon):
                            fills[g["before"]] = {"mm": g["mm"], "ad": None}
                            house_left -= 1
                        elif fon:
                            fills[g["before"]] = {"mm": g["mm"], "ed": True}
                    # किसी खंड के आख़िरी पृष्ठ पर बहुत जगह बची (A3 पर ~15 सेमी, A4 पर ~11 सेमी) → अगला खंड वहीं से, भराव नहीं
                    big_left = 150 if str(job.get("page_size")).upper() == "A3" else 110
                    last_sec = [k for k in SECTION_KEYS if any(section_of(x) == k for x in job["stories"])][-1:]
                    conts |= {k for k, v in tails.items() if v >= big_left} - set(last_sec)
                    pages = new_pages
                    continue
                # जिस खंड के आख़िरी पृष्ठ पर आधे से ज़्यादा जगह बची, अगला खंड वहीं से
                t_now = find_gaps(pdf, job)["tails"]
                more = {k for k, v in t_now.items() if v >= 120} - conts
                last_sec = [k for k in SECTION_KEYS if any(section_of(x) == k for x in job["stories"])][-1:]
                more -= set(last_sec)
                # लेआउट बदलने से किसी खंड के अंत में फिर जगह बची — भराव उतना और बढ़ाएँ
                grow = {k: v for k, v in t_now.items() if v > 35 and k not in conts and k not in more} if fills is not None and rnd < 6 else {}
                # आख़िरी पृष्ठ पर सिर्फ़ भराव (कोई ख़बर नहीं) — भराव ज़्यादा हो गया था; उतना घटाएँ, नया ख़ाली पृष्ठ न बने
                story_max = int(new_pages.get("999998") or 0)  # भराव कहाँ से शुरू हुआ
                if last_sec and tails is not None and total and story_max and total > story_max and rnd < 6:
                    lk = last_sec[0]
                    content_h = (395 if str(job.get("page_size")).upper() == "A3" else 270) * (total - story_max)
                    over = content_h - float(t_now.get(lk, 0)) + 12
                    tails[lk] = max(0.0, float(tails.get(lk, 0)) - over)
                    grow.pop(lk, None)
                    print(f"  ई-पेपर: आख़िरी पृष्ठ सिर्फ़ भराव का था — भराव {over:.0f} मिमी घटाया", flush=True)
                    pages = new_pages
                    continue
                for k, v in grow.items():
                    tails[k] = float(tails.get(k, 0)) + v - 4
                if new_pages == pages and not more and not kept_changed and not grow:
                    break
                conts |= more
                pages = new_pages
            browser.close()
        missing = pdf_font_problem(pdf)
        if missing:
            raise RuntimeError(f"PDF में हिंदी फ़ॉन्ट नहीं लगा ({missing}) — PDF नहीं भेजी")
        Path(out_pdf).write_bytes(pdf)
    if thumb_jpg:
        try:
            front_thumb(out_pdf, thumb_jpg)
        except Exception:  # noqa: BLE001
            pass
    return int(total or 0)


if __name__ == "__main__":
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    n = render_epaper(data["job"], sys.argv[2], {str(k): v for k, v in (data.get("images") or {}).items()},
                      data.get("logo"), sys.argv[2].replace(".pdf", ".jpg"), data.get("mast"))
    print(f"{n} पृष्ठ")
