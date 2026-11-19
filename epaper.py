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

from PIL import Image

ROOT = Path(__file__).resolve().parent
FONT_DIR = ROOT / "fonts"
EP_FONTS = {
    "masthead.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/rozhaone/RozhaOne-Regular.ttf",
    "serif.ttf": "https://raw.githubusercontent.com/google/fonts/main/ofl/notoserifdevanagari/NotoSerifDevanagari%5Bwdth,wght%5D.ttf",
}
SECTION_NAMES = {"b": "बस्तर संभाग", "s": "प्रदेश", "n": "देश"}
H = html.escape


def ensure_ep_fonts() -> None:
    FONT_DIR.mkdir(exist_ok=True)
    for name, url in EP_FONTS.items():
        p = FONT_DIR / name
        if not p.exists() or p.stat().st_size < 50000:
            req = urllib.request.Request(url, headers={"User-Agent": "NewsBot-EPaper"})
            with urllib.request.urlopen(req, timeout=60) as r:
                p.write_bytes(r.read())


def prep_image(path: str, out: Path, max_w: int = 1400) -> str | None:
    """फ़ोटो छोटी करके (PDF हल्की रहे) JPG में"""
    try:
        im = Image.open(path)
        im.load()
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
    dl = st.get("dateline", "")
    paras = []
    for i, b in enumerate(body):
        t = H(str(b).strip())
        if i == 0 and dl:
            t = f"<b class='dl'>{H(dl)}।</b> " + t
        paras.append(f"<p>{t}</p>")
    fig = ""
    if st.get("img"):
        fig = (f"<figure class='{'wide' if 'top' in cls else ''}'><img src='{H(st['img'])}'>"
               f"<figcaption>{H(st.get('caption') or '')}</figcaption></figure>")
    hl = ""
    if "top" in cls and st.get("highlights"):
        hl = "<ul class='hl'>" + "".join(f"<li>{H(x)}</li>" for x in st["highlights"][:3]) + "</ul>"
    tail = (f"<p class='more'>पूरी ख़बर: {H(st.get('short_url') or st.get('url') or '')}</p>"
            if (more or "brief" in cls) and (st.get("short_url") or st.get("url")) else "")
    mk = f"<span class='mk'>QQ{st['id']}QQ</span>"
    kicker = f"<div class='kicker'>{H(st['kicker'])}</div>" if st.get("kicker") else ""
    if "top" in cls:  # खंड की मुख्य ख़बर: शीर्षक और फ़ोटो पूरी चौड़ाई में, पाठ कॉलमों में
        return (f"<div class='span'>{mk}{kicker}<h2 class='h-top'>{H(st['headline'])}</h2>"
                f"<p class='deck'>{H(st.get('summary') or '')}</p>{fig}</div>"
                f"<article class='story'>{hl}{''.join(paras)}{tail}</article>")
    first, rest = (paras[0], paras[1:]) if paras else ("", [])
    return (f"<article class='story {cls}'><div class='head'>{mk}{kicker}<h2>{H(st['headline'])}</h2>{fig}{first}</div>"
            f"{''.join(rest)}{tail}</article>")


def page_size(name: str) -> tuple[str, str]:
    return ("297mm", "420mm") if str(name).upper() == "A3" else ("210mm", "297mm")


def css(job: dict, fonts_inline: bool = False) -> str:
    c = job.get("brand", {}).get("color") or "#b3261e"
    w, h = page_size(job.get("page_size", "A4"))
    a3 = w == "297mm"
    base = 10.6 if not a3 else 11.5
    return f"""
@font-face {{ font-family: Mast; src: url('fonts/masthead.ttf'); }}
@font-face {{ font-family: Serif; src: url('fonts/serif.ttf'); font-weight: 100 900; font-stretch: 62.5% 100%; }}
@page {{ size: {w} {h}; margin: 11mm 10mm 14mm 10mm; }}
* {{ box-sizing: border-box; }}
html {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
body {{ margin: 0; font-family: Serif, serif; font-size: {base}pt; line-height: 1.42; color: #161616; font-stretch: 92%; }}
:root {{ --brand: {c}; --rule: #1d1d1d; --soft: #f4efe9; }}
.mk {{ font-size: 1px; color: #fff; position: absolute; }}
p {{ margin: 0 0 .45em; text-align: justify; }}
.dl {{ font-weight: 700; }}

/* ── मास्टहेड ── */
.mast {{ text-align: center; border-bottom: 3px double var(--rule); padding-bottom: 2mm; position: relative; }}
.mast .topline {{ display: flex; justify-content: space-between; font-size: 8.4pt; color: #333; border-bottom: 1px solid var(--rule); padding-bottom: 1mm; margin-bottom: 1mm; }}
.mast .name {{ padding: 0 38mm; font-family: Mast, Serif; font-size: {60 if not a3 else 92}pt; line-height: 1.02; color: var(--brand); letter-spacing: .5pt; margin: 1mm 0 0; }}
.mast .logo {{ position: absolute; left: 0; top: 9mm; max-height: 20mm; max-width: 34mm; }}
.mast .ear {{ position: absolute; right: 0; top: 9mm; width: 36mm; border: 1px solid var(--rule); padding: 1.5mm; font-size: 7.6pt; line-height: 1.3; text-align: left; }}
.mast .ear b {{ color: var(--brand); }}
.mast .tag {{ font-size: 10pt; font-style: italic; color: #333; margin-top: .5mm; }}
.ribbon {{ display: flex; justify-content: space-between; font-size: 8.6pt; font-weight: 600; border-bottom: 1px solid var(--rule); padding: 1mm 0; }}
.edition {{ background: var(--brand); color: #fff; font-size: 9pt; font-weight: 600; padding: 1mm 3mm; margin: 2mm 0 3mm; display: flex; justify-content: space-between; }}

/* ── मुखपृष्ठ ── */
.front {{ break-after: page; height: calc({h} - 25mm); overflow: hidden; display: flex; flex-direction: column; }}
.front .grid {{ display: grid; grid-template-columns: 1fr 52mm; gap: 4mm; flex: 1; min-height: 0; }}
.front .lead h1 {{ font-size: {30 if not a3 else 40}pt; line-height: 1.12; font-weight: 800; margin: 0 0 2mm; font-stretch: 85%; }}
.front .lead .deck {{ font-size: 12pt; font-weight: 600; color: #333; margin-bottom: 2mm; }}
.front .lead {{ overflow: hidden; min-height: 0; display: flex; flex-direction: column; }}
.front .lead figure img {{ width: 100%; height: {66 if not a3 else 120}mm; aspect-ratio: auto; object-fit: cover; }}
.front .lead .txt {{ flex: 1; min-height: 0; overflow: hidden; }}
.front .lead .txt {{ columns: 2; column-gap: 5mm; column-rule: 1px solid #bbb; }}
.side {{ border-left: 1px solid var(--rule); padding-left: 3mm; font-size: 9pt; }}
.side h3, .briefs h3 {{ font-size: 10.5pt; background: var(--rule); color: #fff; padding: .8mm 2mm; margin: 0 0 2mm; font-weight: 700; }}
.side .ix-sec {{ font-weight: 800; color: var(--brand); margin: 2mm 0 .5mm; font-size: 9.5pt; }}
.side {{ overflow: hidden; min-height: 0; }}
.side .ix {{ display: flex; gap: 2mm; line-height: 1.3; margin-bottom: 1mm; }}
.side .ix span:first-child {{ flex: 1; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }}
.side .ix .pg {{ font-weight: 700; white-space: nowrap; }}
.briefs {{ margin-top: 3mm; border-top: 2px solid var(--rule); padding-top: 2mm; }}
.briefs .row {{ columns: 3; column-gap: 5mm; column-rule: 1px solid #bbb; }}
.briefs .story h2 {{ font-size: 11.5pt; }}

/* ── खंड ── */
.sec {{ break-before: page; columns: {3 if not a3 else 4}; column-gap: 5mm; column-rule: 1px solid #bbb; column-fill: balance; }}
.sechead {{ column-span: all; display: flex; align-items: flex-end; justify-content: space-between; border-bottom: 3px solid var(--brand); margin-bottom: 3mm; padding-bottom: 1mm; }}
.sechead .t {{ font-family: Mast, Serif; font-size: 26pt; color: var(--brand); line-height: 1; }}
.sechead .d {{ font-size: 8.6pt; font-weight: 600; color: #333; }}
.span {{ column-span: all; margin-bottom: 2mm; }}
.kicker {{ font-size: 8.4pt; font-weight: 700; color: var(--brand); text-transform: none; margin-bottom: .5mm; }}
h2 {{ font-size: 13.5pt; line-height: 1.18; font-weight: 800; margin: 0 0 1.5mm; font-stretch: 88%; break-after: avoid; break-inside: avoid; }}
.head {{ break-inside: avoid; }}
h2.h-top {{ font-size: {24 if not a3 else 32}pt; line-height: 1.12; }}
.deck {{ font-size: 11pt; font-weight: 600; color: #333; text-align: left; }}
.story {{ margin-bottom: 3mm; padding-bottom: 2.5mm; border-bottom: 1px solid #999; }}
.story.big h2 {{ font-size: 16pt; }}
figure {{ margin: 0 0 2mm; break-inside: avoid; }}
figure img {{ width: 100%; display: block; aspect-ratio: 4/3; object-fit: cover; }}
figure.wide img {{ aspect-ratio: 21/9; }}
figcaption {{ font-size: 7.6pt; color: #444; margin-top: .6mm; font-style: italic; }}
.hl {{ background: var(--soft); border-left: 3px solid var(--brand); margin: 0 0 2mm; padding: 1.5mm 2mm 1.5mm 5mm; font-size: 9.6pt; font-weight: 600; }}
.hl li {{ margin-bottom: .6mm; }}
.more {{ font-size: 8pt; color: #444; text-align: left; word-break: break-all; }}

/* ── इम्प्रिंट ── */
.imprint {{ column-span: all; break-inside: avoid; margin-top: 4mm; border-top: 3px double var(--rule); padding-top: 2mm; font-size: 8.2pt; line-height: 1.45; color: #222; }}
.imprint b {{ color: #000; }}
.imprint .name {{ font-family: Mast, Serif; font-size: 15pt; color: var(--brand); }}
"""


def section_of(st: dict) -> str:
    return st.get("section") if st.get("section") in ("b", "s", "n") else "s"


def build_html(job: dict, imgs: dict, pages: dict, total: int | None) -> str:
    stories = job["stories"]
    ip = job.get("imprint") or {}
    brand = job.get("brand") or {}
    sec_names = {**SECTION_NAMES, **(job.get("section_names") or {})}
    for st in stories:
        st["img"] = imgs.get(str(st["id"]))
        loc = (st.get("district") or "").strip()
        st["dateline"] = f"{loc}, {job.get('date_short', '')}" if loc else ""
        st["caption"] = st.get("caption") or (st["headline"][:70] + (f" (फ़ोटो: {st['source']})" if st.get("source") else ""))
    # मुखपृष्ठ की प्रमुख ख़बर: प्राथमिकता वाली + फ़ोटो वाली पहले
    order = sorted(stories, key=lambda s: (-(s.get("priority") or 0), 0 if s.get("img") else 1))
    lead = order[0]
    briefs = [s for s in order[1:] if s.get("summary")][:6]

    # वर्ष/अंक/पृष्ठ पट्टी
    pg_txt = f"पृष्ठ {total}" if total else ""
    rib_l = " • ".join(x for x in [job.get("volume_text", ""), job.get("place", "")] if x)
    rib_r = " • ".join(x for x in [pg_txt, ip.get("price", "")] if x)
    logo = f"<img class='logo' src='{H(job['logo_file'])}'>" if job.get("logo_file") else ""
    ear = ""
    if job.get("ear"):
        ear = f"<div class='ear'>{job['ear']}</div>"
    mast = f"""
<div class='mast'>
  <div class='topline'><span>{H(ip.get('rni_label', 'RNI'))} : {H(ip.get('rni', '—'))}</span><span>{H(job.get('edition_label', ''))}</span><span>{H(brand.get('site', ''))}</span></div>
  {logo}{ear}
  <div class='name'>{H(job.get('name', ''))}</div>
  <div class='tag'>{H(job.get('tagline', ''))}</div>
</div>
<div class='ribbon'><span>{H(rib_l)}</span><span>{H(job.get('weekday', ''))}, {H(job.get('date', ''))}</span><span>{H(rib_r)}</span></div>
<div class='edition'><span>{H(job.get('period_text', ''))}</span><span>कुल ख़बरें: {len(stories)}</span></div>"""

    # इस अंक में (पृष्ठ संख्या दूसरे दौर में)
    idx = ""
    budget = 13 if job.get("page_size", "A4") != "A3" else 22  # मुखपृष्ठ पर जगह के हिसाब से
    for key in ("b", "s", "n"):
        lst = [s for s in stories if section_of(s) == key and s is not lead]
        if not lst:
            continue
        idx += f"<div class='ix-sec'>{H(sec_names[key])}</div>"
        for s in lst[:max(1, min(6, budget))]:
            budget -= 1
            p = pages.get(str(s["id"]))
            idx += f"<div class='ix'><span>{H(s['headline'])}</span><span class='pg'>{'पृ. ' + str(p) if p else ''}</span></div>"
    lead_fig = f"<figure><img src='{H(lead['img'])}'><figcaption>{H(lead['caption'])}</figcaption></figure>" if lead.get("img") else ""
    body, n = [], 0
    for i, b in enumerate(lead.get("body") or []):
        if n > (1300 if lead.get("img") else 2600) and body:
            break
        t = H(str(b).strip())
        if i == 0 and lead.get("dateline"):
            t = f"<b class='dl'>{H(lead['dateline'])}।</b> " + t
        body.append(f"<p>{t}</p>")
        n += len(b)
    lp = pages.get(str(lead["id"]))
    lead_more = f"<p class='more'>पूरी ख़बर: {H(lead.get('short_url') or lead.get('url') or '')}{f' • पृष्ठ {lp} भी देखें' if lp and lp > 1 else ''}</p>"
    front = f"""
<section class='front'>{mast}
 <div class='grid'>
  <div class='lead'><span class='mk'>QQL{lead['id']}QQ</span>
    <h1>{H(lead['headline'])}</h1><p class='deck'>{H(lead.get('summary') or '')}</p>{lead_fig}
    <div class='txt'>{''.join(body)}{lead_more}</div>
  </div>
  <div class='side'><h3>इस अंक में</h3>{idx}</div>
 </div>
 {brief_block(briefs, pages)}
</section>"""

    # खंड
    secs = ""
    last_key = None
    for key in ("b", "s", "n"):
        lst = [s for s in stories if section_of(s) == key]
        if not lst:
            continue
        last_key = key
        lst.sort(key=lambda s: (-(s.get("priority") or 0), 0 if s.get("img") else 1))
        top, rest = lst[0], lst[1:]
        inner = story_html(top, "top")
        for i, s in enumerate(rest):
            inner += story_html(s, "big" if (s.get("priority") or 0) >= 10 else "")
        secs += (f"<section class='sec' data-k='{key}'><div class='sechead'><span class='t'>{H(sec_names[key])}</span>"
                 f"<span class='d'>{H(job.get('name', ''))} • {H(job.get('date', ''))}</span></div>{inner}</section>")
    if last_key:
        secs = secs[: secs.rfind("</section>")] + imprint_html(job) + "</section>"
    else:
        secs = f"<section class='sec'>{imprint_html(job)}</section>"
    return (f"<!doctype html><html lang='hi'><head><meta charset='utf-8'><style>{css(job)}</style></head>"
            f"<body>{front}{secs}</body></html>")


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
    return (f"<div class='imprint'><span class='name'>{H(job.get('name', ''))}</span> — "
            + " &nbsp;|&nbsp; ".join(rows) + "</div>")


def footer_template(job: dict, font_b64: str) -> str:
    """हर पृष्ठ के नीचे: नाम • दिनांक • पृष्ठ X/Y (फ़ॉन्ट साथ में, ताकि हिंदी सही दिखे)"""
    return (f"<style>@font-face{{font-family:F;src:url(data:font/ttf;base64,{font_b64});}}"
            f".f{{font-family:F;font-size:8px;width:100%;margin:0 10mm;display:flex;justify-content:space-between;"
            f"border-top:1px solid #333;padding-top:2px;color:#222}}</style>"
            f"<div class='f'><span>{H(job.get('name', ''))} • {H(job.get('date', ''))}</span>"
            f"<span>{H((job.get('brand') or {}).get('site', ''))}</span>"
            f"<span>पृष्ठ <span class='pageNumber'></span>/<span class='totalPages'></span></span></div>")


# मुखपृष्ठ एक ही पृष्ठ में आए: जगह कम हो तो पहले "संक्षेप में" की आख़िरी ख़बर, फिर मुख्य ख़बर का आख़िरी
# पैराग्राफ़, फिर "इस अंक में" की आख़िरी पंक्ति हटाते जाएँ (बीच से कटा वाक्य कभी नहीं)
FIT_FRONT = """
() => {
  const f = document.querySelector('.front'); if (!f) return;
  const over = el => el && (el.scrollHeight > el.clientHeight + 1 || el.scrollWidth > el.clientWidth + 1);
  const all = () => [f, f.querySelector('.lead'), f.querySelector('.lead .txt'), f.querySelector('.side')];
  for (let i = 0; i < 80; i++) {
    const [F, L, T, S] = all();
    if (over(S)) { const x = S.querySelectorAll('.ix'); if (x.length) { x[x.length - 1].remove(); continue; } }
    if (!(over(F) || over(L) || over(T))) break;
    const b = f.querySelectorAll('.briefs article');
    const ps = f.querySelectorAll('.lead .txt p:not(.more)');
    const img = f.querySelector('.lead figure img');
    if (b.length > 3) { b[b.length - 1].remove(); continue; }
    if (img && !img.dataset.small) { img.dataset.small = 1; img.style.height = '52mm'; continue; }
    if (ps.length > 2) { ps[ps.length - 1].remove(); continue; }
    if (b.length) { b[b.length - 1].remove(); if (b.length === 1) f.querySelector('.briefs').remove(); continue; }
    if (ps.length > 1) { ps[ps.length - 1].remove(); continue; }
    break;
  }
  f.querySelectorAll('.ix-sec').forEach(h => { const n = h.nextElementSibling; if (!n || !n.classList.contains('ix')) h.remove(); });
}
"""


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
                  thumb_jpg: str | None = None) -> int:
    """image_paths: {story_id: local file} — लौटाता है पृष्ठ संख्या"""
    from playwright.sync_api import sync_playwright

    ensure_ep_fonts()
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        (t / "fonts").mkdir()
        for f in ("masthead.ttf", "serif.ttf"):
            (t / "fonts" / f).write_bytes((FONT_DIR / f).read_bytes())
        imgs = {}
        for sid, p in image_paths.items():
            name = prep_image(p, t / f"img{sid}.jpg")
            if name:
                imgs[sid] = name
        if logo_path:
            try:
                lg = Image.open(logo_path)
                lg.save(t / "logo.png")
                job = dict(job, logo_file="logo.png")
            except Exception:  # noqa: BLE001
                pass
        fb64 = base64.b64encode((FONT_DIR / "serif.ttf").read_bytes()).decode()
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            page = browser.new_page()
            pages: dict = {}
            total = None
            pdf = b""
            for _ in range(2):  # पहला दौर: पृष्ठ संख्याएँ पता करने के लिए; दूसरा: अंतिम
                (t / "index.html").write_text(build_html(job, imgs, pages, total), encoding="utf-8")
                page.goto((t / "index.html").as_uri())
                page.evaluate("document.fonts.ready")
                page.wait_for_load_state("networkidle")
                page.emulate_media(media="print")
                page.set_viewport_size({"width": 718 if job.get("page_size", "A4") != "A3" else 1047, "height": 1123})  # पृष्ठ की छपाई-चौड़ाई
                page.evaluate(FIT_FRONT)
                pdf = page.pdf(prefer_css_page_size=True, print_background=True, display_header_footer=True,
                               header_template="<span></span>", footer_template=footer_template(job, fb64),
                               margin={"top": "11mm", "bottom": "14mm", "left": "10mm", "right": "10mm"})
                pages, total = find_pages(pdf)
            browser.close()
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
                      data.get("logo"), sys.argv[2].replace(".pdf", ".jpg"))
    print(f"{n} पृष्ठ")
