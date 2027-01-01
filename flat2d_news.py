"""NewsBot: फ्लैट 2D एक्सप्लेनर ढाँचा (template = "flat2d") — ख़बर को एनिमेटेड सपाट चित्रों में।
ब्रांड का नाम/रंग/साइट/लोगो डैशबोर्ड के brand से आते हैं। 1080x1920; आवाज़ (मौजूद हो) और संगीत मिलाकर।
"""
import crime_video
import json, os, re, subprocess, sys

import strips

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
W, H, FPS, SCALE = 720, 1280, 30, 1.5   # 720x1280 पर बनाकर 1.5 गुना → 1080x1920


def _log(m):
    print(m, flush=True)


def lighten(hexc: str, f: float) -> str:
    h = hexc.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    r, g, b = (int(c + (255 - c) * f) for c in (r, g, b))
    return "#%02x%02x%02x" % (r, g, b)


def darken(hexc: str, f: float) -> str:
    h = hexc.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#%02x%02x%02x" % (int(r * (1 - f)), int(g * (1 - f)), int(b * (1 - f)))


def brand_from(brand: dict) -> dict:
    """डैशबोर्ड के brand {name, site, color, logo_path} से ढाँचे का रंग-रूप।"""
    col = str(brand.get("color") or "#c0392b")
    if not re.match(r"^#[0-9a-fA-F]{6}$", col):
        col = "#c0392b"
    name = str(brand.get("name") or "NewsBot")
    site = str(brand.get("site") or "")
    lp = brand.get("logo_path") or ""
    return {"name": name, "tag": site, "full": name, "line": "", "foot": site or name, "site": site,
            "follow": "", "logo_abs": lp if lp and os.path.exists(lp) else "", "mono": (name.replace("|", " ").split() or ["N"])[-1][:2],
            "bg": "#F4F1EA", "dot": "#E2DCCD", "bar": darken(col, 0.55), "accent": col, "title": darken(col, 0.6), "sub": darken(col, 0.2),
            "c1": darken(col, 0.45), "c2": col, "c3": "#2A6F97", "c4": "#E9A03B", "endbg": darken(col, 0.6),
            "endline": "", "endline2": ""}


# विषय के शब्दों से चित्र चुनना (हिंदी + अंग्रेज़ी)
MOTIFS = [
    ("money", r"₹|रुपय|पैसा|धन|बजट|खर्च|राशि|फ़ीस|फीस|वेतन|छात्रवृत्ति|भुगतान|बैंक|loan|ऋण|money|budget|fee|pay|bank|price|cost"),
    ("doc", r"आवेदन|फ़ॉर्म|फॉर्म|दस्तावेज|कागज|प्रमाण|रिकॉर्ड|आधार|राशन|कार्ड|नियम|कानून|अधिकार|document|form|apply|card|rule|law|right"),
    ("school", r"शिक्षा|स्कूल|पढ़|छात्र|विद्यार्थ|परीक्षा|कॉलेज|किताब|ज्ञान|school|study|student|exam|learn|book"),
    ("health", r"स्वास्थ्य|अस्पताल|दवा|बीमारी|टीका|इलाज|सेहत|स्वच्छ|health|hospital|doctor|medicine|vaccine"),
    ("farm", r"किसान|खेत|फसल|खेती|पौधा|पेड़|पर्यावरण|जल|पानी|मौसम|farm|crop|plant|tree|water|rain"),
    ("phone", r"मोबाइल|फ़ोन|फोन|ऑनलाइन|इंटरनेट|ऐप|साइबर|डिजिटल|सॉफ्टवेयर|वेबसाइट|phone|online|app|cyber|digital|software|website"),
    ("shield", r"सुरक्षा|धोखा|ठगी|चेतावनी|सावधान|अपराध|पुलिस|नशा|scam|fraud|safe|security|warning|crime"),
    ("work", r"नौकरी|रोज़गार|रोजगार|काम|व्यापार|कारोबार|हुनर|कौशल|job|work|career|skill|business"),
    ("vote", r"चुनाव|वोट|मतदान|सरपंच|पंच|ग्राम सभा|सभा|सरकार|योजना|विधायक|सांसद|vote|election|scheme|government"),
    ("people", r"महिला|बच्च|परिवार|समाज|लोग|समुदाय|युवा|बुज़ुर्ग|women|child|family|people|youth|community"),
]


NEW_MOTIFS = [
    ("space", r"उपग्रह|नासा|अंतरिक्ष|इसरो|चंद्र|रॉकेट|सैटेलाइट|satellite|nasa|space|isro|rocket|moon|orbit"),
    ("fire", r"आग|विस्फोट|धमाका|जल गय|जली|fire|blast|explosion"),
    ("vehicle", r"सड़क|हादसा|दुर्घटना|गाड़ी|वाहन|ट्रक|टक्कर|यातायात|बाइक|road|accident|vehicle|traffic|truck"),
    ("train", r"रेल|ट्रेन|स्टेशन|train|railway"),
    ("scales", r"न्यायालय|अदालत|कोर्ट|हाईकोर्ट|फ़ैसला|फैसला|जज|सज़ा|सजा|court|judge|verdict"),
    ("sports", r"क्रिकेट|मैच|खिलाड़ी|ओलंपिक|टूर्नामेंट|ट्रॉफी|cricket|match|sport|player|olympic|trophy"),
    ("bolt", r"बिजली|ऊर्जा|सोलर|power|electric|energy|solar"),
    ("temple", r"मंदिर|पूजा|त्योहार|उत्सव|दीपावली|temple|festival|puja"),
    ("weather", r"बारिश|ठंड|कोहरा|तूफ़ान|तूफान|बाढ़|गर्मी|तापमान|मौसम|rain|storm|flood|weather|cold"),
    ("water", r"नदी|बांध|पेयजल|तालाब|जलाशय|river|dam|drinking"),
    ("globe", r"दुनिया|विश्व|अंतरराष्ट्रीय|अंतर्राष्ट्रीय|वैश्विक|पृथ्वी|धरती|globe|world|earth|international|global"),
    ("calendar", r"तारीख|तिथि|कैलेंडर|date|calendar|schedule"),
    ("camera", r"तस्वीर|फोटो|फ़ोटो|वीडियो|कैमरा|photo|picture|image|camera|video"),
]


def pick_motif(sc: dict, i: int) -> str:
    if sc.get("motif"):
        return sc["motif"]
    own = " ".join([sc.get("headline") or "", sc.get("visual_query") or "", " ".join(sc.get("bullets") or []),
                    sc.get("narration") or ""]).lower()
    ctx = (sc.get("ctx") or "").lower()
    # पहले इस दृश्य के अपने शब्द (विशिष्ट विषय पहले), फिर पूरी ख़बर का संदर्भ; कुछ न मिले तो तटस्थ "ख़बर" चित्र
    for txt in (own, ctx):
        if not txt:
            continue
        for name, rx in NEW_MOTIFS + MOTIFS:
            if re.search(rx, txt):
                return name
    return "news"


def split_lines(text: str, per: int = 22, maxlines: int = 2):
    """कैप्शन को ≤ maxlines पंक्तियों में शब्द-सीमा पर बाँटना।"""
    words = (text or "").split()
    lines, cur = [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > per:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return [lines[k:k + maxlines] for k in range(0, len(lines), maxlines)] or [[""]]


def caption_pages(narration: str, lead: float, dur: float):
    """[(शुरू, [पंक्ति1, पंक्ति2]), ...] — अक्षरों के अनुपात में समय बाँटकर।"""
    pages = split_lines(narration)
    tot = sum(len(" ".join(p)) for p in pages) or 1
    t0, t1 = lead, max(lead + 1.0, dur - 0.25)
    out, acc = [], 0
    for p in pages:
        out.append((t0 + (t1 - t0) * acc / tot, p))
        acc += len(" ".join(p))
    return out


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><style>
@font-face{font-family:MK;font-weight:400;src:url(%(F)s/reg.ttf)}
@font-face{font-family:MK;font-weight:700;src:url(%(F)s/semi.ttf)}
@font-face{font-family:MK;font-weight:800;src:url(%(F)s/bold.ttf)}
html,body{margin:0;background:%(bg)s;overflow:hidden}
svg{display:block;width:720px;height:1280px;font-family:MK,FreeSans,sans-serif}
.t{font-weight:800;text-anchor:middle}.s{font-weight:700;text-anchor:middle}
g.e{transform-box:fill-box;transform-origin:center}
</style></head><body>
<svg id="v" viewBox="0 0 720 1280" xmlns="http://www.w3.org/2000/svg">
<defs><pattern id="dots" width="36" height="36" patternUnits="userSpaceOnUse"><circle cx="6" cy="6" r="2" fill="%(dot)s"/></pattern></defs>
<rect width="720" height="1280" fill="%(bg)s"/><rect width="720" height="1280" fill="url(#dots)"/>
<g id="scene"></g>
<g id="chrome"></g>
</svg>
<script>
const B=%(brand)s, D=%(data)s;
const C={ink:'#2B2118',cream:B.bg,c1:B.c1,c2:B.c2,c3:B.c3,c4:B.c4,gold:B.accent,sand:B.dot,white:'#fff'};
const ease=p=>p<0?0:p>1?1:1-Math.pow(1-p,3);
const back=p=>{p=Math.max(0,Math.min(1,p));const c=1.9;return 1+(c+1)*Math.pow(p-1,3)+c*Math.pow(p-1,2)};
const cv=document.createElement('canvas').getContext('2d');
function wrap(txt,size,maxW,wt){cv.font=(wt||800)+' '+size+'px MK';const w=txt.split(/\s+/),L=[];let c='';
 for(const x of w){const t=c?c+' '+x:x;if(cv.measureText(t).width>maxW&&c){L.push(c);c=x}else c=t}if(c)L.push(c);return L}
function fitLines(txt,size,maxW,maxLines,min){let s=size,L=wrap(txt,s,maxW);while(L.length>maxLines&&s>(min||30)){s-=4;L=wrap(txt,s,maxW)}return [L,s]}
const T=(x,y,txt,sz=64,fill=C.ink,cls='t')=>`<text class="${cls}" x="${x}" y="${y}" font-size="${sz}" style="fill:${fill}">${txt}</text>`;
const LINES=(x,y,L,sz,fill,gap)=>L.map((l,i)=>T(x,y+i*(gap||sz*1.15),l,sz,fill)).join('');
const stroke=`stroke="${C.ink}" stroke-width="5" stroke-linejoin="round"`;
const person=(x,y,col,s=1)=>`<g transform="translate(${x} ${y}) scale(${s})"><rect x="-24" y="-52" width="48" height="52" rx="20" fill="${col}" ${stroke}/><circle cx="0" cy="-74" r="22" fill="#F1C9A0" ${stroke}/><path d="M-22 -80 q22 -26 44 0" fill="${C.ink}"/></g>`;
const hut=(x,y,s=1,col=C.c2)=>`<g transform="translate(${x} ${y}) scale(${s})"><rect x="-50" y="-60" width="100" height="60" fill="${C.sand}" ${stroke}/><path d="M-66 -58 L0 -118 L66 -58 Z" fill="${col}" ${stroke}/><rect x="-14" y="-38" width="28" height="38" fill="${C.ink}"/></g>`;
const tree=(x,y,s=1)=>`<g transform="translate(${x} ${y}) scale(${s})"><rect x="-10" y="-80" width="20" height="80" fill="#7A4B2E" ${stroke}/><circle cx="0" cy="-116" r="58" fill="#4E8B52" ${stroke}/></g>`;
const ground=(y)=>`<rect x="0" y="${y}" width="720" height="${1060-y}" fill="${C.sand}"/><rect x="0" y="${y}" width="720" height="8" fill="${C.ink}"/>`;
const pill=(x,y,w,txt,col,fg,sz)=>`<g><rect x="${x-w/2}" y="${y-38}" width="${w}" height="68" rx="34" fill="${col}" ${stroke}/>${T(x,y+12,txt,sz||36,fg||'#fff')}</g>`;
const coin=(x,y,r,sym)=>`<g><circle cx="${x}" cy="${y}" r="${r}" fill="${C.gold}" ${stroke}/>${T(x,y+r*0.35,sym||'₹',r*1.1)}</g>`;
const MOT={
 money:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-130" y="-70" width="260" height="140" rx="16" fill="#fff" ${stroke}/>${coin(0,0,52)}<rect x="-110" y="-52" width="34" height="14" rx="7" fill="${C.c1}"/><rect x="76" y="38" width="34" height="14" rx="7" fill="${C.c1}"/></g>`,
 doc:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-90" y="-120" width="180" height="230" rx="12" fill="#fff" ${stroke}/>${[-70,-34,2,38].map(v=>`<rect x="-62" y="${v}" width="124" height="12" rx="6" fill="${C.sand}"/>`).join('')}<path d="M-50 74 l22 22 l50 -52" fill="none" stroke="${C.c1}" stroke-width="12" stroke-linecap="round"/></g>`,
 school:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-110" y="-40" width="220" height="110" fill="${C.sand}" ${stroke}/><path d="M-130 -38 L0 -110 L130 -38 Z" fill="${C.c2}" ${stroke}/><rect x="-22" y="8" width="44" height="62" fill="${C.ink}"/>${[-76,56].map(v=>`<rect x="${v}" y="-12" width="30" height="34" fill="${C.c3}" ${stroke}/>`).join('')}</g>`,
 health:(x,y)=>`<g transform="translate(${x} ${y})"><circle r="104" fill="#fff" ${stroke}/><rect x="-22" y="-66" width="44" height="132" rx="8" fill="${C.c2}"/><rect x="-66" y="-22" width="132" height="44" rx="8" fill="${C.c2}"/></g>`,
 farm:(x,y)=>`<g transform="translate(${x} ${y})">${tree(-70,70,1.0)}${tree(80,70,0.8)}<rect x="-150" y="70" width="300" height="12" fill="${C.ink}"/>${coin(0,-90,34,'☀')}</g>`,
 phone:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-70" y="-124" width="140" height="248" rx="26" fill="${C.ink}"/><rect x="-58" y="-104" width="116" height="196" rx="8" fill="#fff"/><circle cx="0" cy="-30" r="30" fill="${C.c3}"/><rect x="-40" y="22" width="80" height="12" rx="6" fill="${C.sand}"/><rect x="-40" y="46" width="56" height="12" rx="6" fill="${C.sand}"/></g>`,
 shield:(x,y)=>`<g transform="translate(${x} ${y})"><path d="M0 -120 L100 -80 L100 10 Q100 80 0 124 Q-100 80 -100 10 L-100 -80 Z" fill="${C.c1}" ${stroke}/><path d="M-42 4 l30 30 l56 -64" fill="none" stroke="#fff" stroke-width="16" stroke-linecap="round" stroke-linejoin="round"/></g>`,
 work:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-110" y="-50" width="220" height="140" rx="16" fill="${C.c2}" ${stroke}/><rect x="-44" y="-86" width="88" height="40" rx="12" fill="none" stroke="${C.ink}" stroke-width="10"/><rect x="-110" y="8" width="220" height="14" fill="${C.ink}"/><rect x="-16" y="-2" width="32" height="34" rx="6" fill="${C.gold}" ${stroke}/></g>`,
 vote:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-90" y="-20" width="180" height="130" rx="10" fill="${C.c2}" ${stroke}/><rect x="-46" y="-20" width="92" height="14" fill="${C.ink}"/><g transform="translate(0 -70)"><rect x="-34" y="-46" width="68" height="86" fill="#fff" ${stroke}/><path d="M-16 0l12 14 22-30" fill="none" stroke="${C.c1}" stroke-width="10" stroke-linecap="round"/></g></g>`,
 people:(x,y)=>`<g transform="translate(${x} ${y})">${person(-110,70,C.c3,1.5)}${person(0,84,C.c4,1.9)}${person(110,70,C.c1,1.5)}</g>`
};
Object.assign(MOT,{
 space:(x,y)=>`<g transform="translate(${x} ${y})"><circle r="92" fill="#4A90C8" ${stroke}/><path d="M-58 -26 q18 -36 54 -14 q-8 34 -30 34 q-14 0 -24 -20z" fill="#4E8B52"/><path d="M16 22 q36 -14 48 18 q-34 22 -48 -18z" fill="#4E8B52"/><ellipse rx="150" ry="44" transform="rotate(-24)" fill="none" stroke="${C.ink}" stroke-width="5" stroke-dasharray="14 10"/><g transform="translate(112 -72) rotate(-24)"><rect x="-56" y="-9" width="30" height="18" fill="${C.c2}" ${stroke}/><rect x="26" y="-9" width="30" height="18" fill="${C.c2}" ${stroke}/><rect x="-20" y="-16" width="40" height="32" rx="6" fill="${C.gold}" ${stroke}/></g></g>`,
 globe:(x,y)=>`<g transform="translate(${x} ${y})"><circle r="104" fill="#4A90C8" ${stroke}/><ellipse rx="44" ry="104" fill="none" stroke="${C.ink}" stroke-width="5"/><path d="M-104 0 H104 M-90 -52 H90 M-90 52 H90" stroke="${C.ink}" stroke-width="5" fill="none"/></g>`,
 camera:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-120" y="-70" width="240" height="160" rx="22" fill="${C.ink}"/><rect x="-50" y="-96" width="100" height="40" rx="10" fill="${C.ink}"/><circle cy="10" r="58" fill="#fff" ${stroke}/><circle cy="10" r="34" fill="#4A90C8" ${stroke}/><circle cx="86" cy="-44" r="10" fill="${C.gold}"/></g>`,
 calendar:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-110" y="-100" width="220" height="210" rx="18" fill="#fff" ${stroke}/><rect x="-110" y="-100" width="220" height="56" rx="18" fill="${C.c1}" ${stroke}/>${[-60,0,60].map(a=>[-10,40,90].map(b=>`<rect x="${a-18}" y="${b-8}" width="36" height="28" rx="6" fill="${C.sand}"/>`).join('')).join('')}</g>`,
 weather:(x,y)=>`<g transform="translate(${x} ${y})"><path d="M-90 20 q-40 0 -40 -36 q0 -36 44 -34 q14 -50 72 -40 q54 8 52 52 q50 -4 50 36 q0 22 -30 22 Z" fill="#fff" ${stroke}/>${[-60,-10,40].map(a=>`<path d="M${a} 50 l-12 40" stroke="#4A90C8" stroke-width="10" stroke-linecap="round"/>`).join('')}</g>`,
 fire:(x,y)=>`<g transform="translate(${x} ${y})"><path d="M0 -120 C30 -70 90 -40 80 30 C74 90 30 118 0 118 C-40 118 -86 84 -80 28 C-76 -10 -50 -20 -44 -56 C-20 -40 -10 -80 0 -120Z" fill="${C.c1}" ${stroke}/><path d="M0 -10 C20 20 50 30 40 66 C34 90 14 100 0 100 C-22 100 -44 84 -40 60 C-36 36 -10 30 0 -10Z" fill="${C.gold}"/></g>`,
 vehicle:(x,y)=>`<g transform="translate(${x} ${y})"><path d="M-130 30 V-10 L-90 -20 L-60 -70 H50 L90 -20 L130 -8 V30Z" fill="${C.c2}" ${stroke}/><path d="M-50 -54 H-6 V-20 H-76Z M6 -54 H42 L66 -20 H6Z" fill="#fff" ${stroke}/><circle cx="-76" cy="34" r="26" fill="${C.ink}"/><circle cx="76" cy="34" r="26" fill="${C.ink}"/><circle cx="-76" cy="34" r="10" fill="#fff"/><circle cx="76" cy="34" r="10" fill="#fff"/></g>`,
 train:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-90" y="-110" width="180" height="190" rx="26" fill="${C.c1}" ${stroke}/><rect x="-62" y="-84" width="124" height="70" rx="10" fill="#fff" ${stroke}/><circle cx="-44" cy="40" r="12" fill="${C.gold}"/><circle cx="44" cy="40" r="12" fill="${C.gold}"/><path d="M-70 110 L-100 140 M70 110 L100 140" stroke="${C.ink}" stroke-width="10"/></g>`,
 scales:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-8" y="-100" width="16" height="190" fill="${C.ink}"/><rect x="-60" y="84" width="120" height="22" rx="8" fill="${C.ink}"/><rect x="-120" y="-96" width="240" height="14" rx="7" fill="${C.ink}"/>${[-120,120].map(a=>`<path d="M${a} -88 L${a-44} 0 H${a+44}Z" fill="none" stroke="${C.ink}" stroke-width="5"/><path d="M${a-54} 0 H${a+54} q0 44 -54 44 q-54 0 -54 -44Z" fill="${C.gold}" ${stroke}/>`).join('')}</g>`,
 sports:(x,y)=>`<g transform="translate(${x} ${y})"><path d="M-70 -100 H70 V-30 Q70 40 0 50 Q-70 40 -70 -30Z" fill="${C.gold}" ${stroke}/><path d="M-70 -80 H-110 Q-110 -20 -64 -10 M70 -80 H110 Q110 -20 64 -10" fill="none" stroke="${C.ink}" stroke-width="9"/><rect x="-12" y="50" width="24" height="40" fill="${C.gold}" ${stroke}/><rect x="-60" y="90" width="120" height="26" rx="8" fill="${C.c1}" ${stroke}/></g>`,
 bolt:(x,y)=>`<g transform="translate(${x} ${y})"><path d="M20 -124 L-70 16 H-8 L-30 124 L76 -26 H8Z" fill="${C.gold}" ${stroke}/></g>`,
 temple:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-100" y="20" width="200" height="90" fill="${C.sand}" ${stroke}/><path d="M-70 20 Q-70 -70 0 -110 Q70 -70 70 20Z" fill="${C.c2}" ${stroke}/><rect x="-4" y="-150" width="8" height="46" fill="${C.ink}"/><path d="M4 -150 L44 -138 L4 -126Z" fill="${C.c1}"/><path d="M-22 110 V64 Q0 40 22 64 V110Z" fill="${C.ink}"/></g>`,
 water:(x,y)=>`<g transform="translate(${x} ${y})"><path d="M0 -124 C50 -50 96 -10 96 44 C96 96 54 124 0 124 C-54 124 -96 96 -96 44 C-96 -10 -50 -50 0 -124Z" fill="#4A90C8" ${stroke}/><path d="M-50 40 Q-50 80 -10 90" fill="none" stroke="#fff" stroke-width="12" stroke-linecap="round"/></g>`,
 news:(x,y)=>`<g transform="translate(${x} ${y})"><rect x="-120" y="-100" width="240" height="200" rx="14" fill="#fff" ${stroke}/><rect x="-96" y="-78" width="192" height="44" rx="6" fill="${C.c1}"/>${[-6,22,50].map(v=>`<rect x="-96" y="${v}" width="110" height="10" rx="5" fill="${C.sand}"/>`).join('')}<rect x="30" y="-6" width="66" height="66" rx="8" fill="${C.c2}" ${stroke}/></g>`
});
const shapeS=(m,x,y,s)=>D.art?artG(x,y,s*0.8):`<g transform="translate(${x} ${y}) scale(${s})">${(MOT[m]||MOT.news)(0,0)}</g>`;
const artG=(x,y,k)=>`<g transform="translate(${x} ${y}) scale(${k})"><circle r="168" fill="${C.sand}" opacity="0.6"/>${D.art}</g>`;
const shape=(m,x,y)=>D.art?artG(x,y,1.2):(MOT[m]||MOT.news)(x,y);
// ---- दृश्य-निर्माण: हर तत्व [शुरू-सेकंड, प्रभाव, svg] ----
const NUMB=(n,x,y)=>`<g><circle cx="${x}" cy="${y}" r="58" fill="${C.c1}" ${stroke}/>${T(x,y+26,String(n),76,'#fff')}</g>`;
function build(){
 const sc=D.sc, els=[], i=D.i, hl=sc.headline||'', bl=(sc.bullets||[]).filter(Boolean).slice(0,3);
 const [L,fs]=fitLines(hl,sc.kind==='title'?96:76,620,sc.kind==='title'?3:2,44);
 const m=D.motif;
 if(sc.kind==='outro'){return {els:[], outro:true}}
 if(B.theme){
  const K=B.theme, ink=B.ink, card=B.card, A=B.accent;
  const box=(x,y,w,h,f,st)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="26" fill="${f}" stroke="${st||'none'}" stroke-width="4"/>`;
  // पृष्ठभूमि की सजावट
  let d='';
  if(K==='tech'){for(let x=40;x<720;x+=80)d+=`<path d="M${x} 112 V1070" stroke="${B.dot}" stroke-width="2"/>`;for(let y=150;y<1070;y+=80)d+=`<path d="M0 ${y} H720" stroke="${B.dot}" stroke-width="2"/>`;
   d+=`<path d="M0 960 H130 L180 1010 H420 M720 150 H650 L625 126 H540" fill="none" stroke="${A}" stroke-width="4" opacity="0.7"/><circle cx="420" cy="1010" r="9" fill="${A}"/><circle cx="540" cy="126" r="9" fill="${A}"/>`;}
  if(K==='geo'){for(let k=0;k<6;k++)d+=`<path d="M-20 ${860+k*38} C160 ${780+k*38} 300 ${960+k*30} 470 ${870+k*34} S700 ${820+k*38} 760 ${880+k*36}" fill="none" stroke="${k==2?A:B.dot}" stroke-width="${k==2?22:4}" opacity="${k==2?0.55:1}"/>`;}
  if(K==='timeline'){for(let x=30;x<720;x+=55)d+=`<path d="M${x} 118 v${x%%110===30?22:12}" stroke="${B.sub}" stroke-width="4" opacity="0.5"/>`;d+=`<path d="M0 118 H720" stroke="${B.sub}" stroke-width="4" opacity="0.5"/>`;}
  if(K==='person'){d+=box(22,118,676,946,'none',A)+`<rect x="36" y="132" width="648" height="918" rx="18" fill="none" stroke="${A}" stroke-width="1.5" opacity="0.6"/>`;}
  if(K==='success'){for(let k=0;k<13;k++){const g=Math.PI*(1+k/12);d+=`<path d="M360 1060 L${360+Math.cos(g)*700} ${1060+Math.sin(g)*700} L${360+Math.cos(g+0.12)*700} ${1060+Math.sin(g+0.12)*700}Z" fill="${B.dot}" opacity="0.55"/>`;}
   for(let k=0;k<4;k++)d+=`<rect x="${90+k*140}" y="${1030-k*34}" width="120" height="${30+k*34}" rx="8" fill="${A}" opacity="${0.35+k*0.2}"/>`;}
  els.push([0,'fade',d]);
  const chip=(y,t)=>pill(360,y,Math.max(220,50+t.length*24),t,A,K==='tech'?'#06121F':'#fff',30);
  if(sc.kind==='cover'){
   els.push([0.1,'pop',chip(190,sc.tag||B.label)]);
   const [tt,ts]=fitLines(hl,76,620,4,44);
   els.push([0.35,'rise',LINES(360,320,tt,ts,B.title,ts*1.25)]);
   const cy=Math.max(720,320+tt.length*ts*1.25+170);
   if(sc.initials) els.push([0.9,'pop',`<circle cx="360" cy="${cy}" r="150" fill="${card}"/><circle cx="360" cy="${cy}" r="170" fill="none" stroke="${A}" stroke-width="6"/>`+T(360,cy+22,sc.initials,66,ink)]);
   else els.push([0.9,'pop',`<circle cx="360" cy="${cy}" r="150" fill="${card}" opacity="0.9"/>`+shapeS(m,360,cy,1.25)]);
  } else {
   const [hh,hs]=fitLines(hl,56,620,2,38);
   els.push([0.05,'rise',LINES(360,205,hh,hs,B.title,hs*1.2)]);
   if(sc.kind==='stat'){
    const [vl,vs]=fitLines(sc.stat.value,170,560,1,70), [ll,ls]=fitLines(sc.stat.label,46,560,2,32);
    els.push([0.35,'pop',box(60,330,600,420,card,A)+T(360,540,vl[0],vs,K==='tech'?A:ink)+LINES(360,640,ll,ls,ink,ls*1.25)]);
    els.push([1.1,'pop',shape(m,360,920)]);
   } else if(sc.kind==='timeline'){
    const ev=sc.events||[], gap=Math.min(240,700/Math.max(1,ev.length));
    els.push([0.2,'fade',`<path d="M110 340 V${340+gap*(ev.length-1)+60}" stroke="${A}" stroke-width="10" stroke-linecap="round"/>`]);
    ev.forEach((e,k)=>{const y=370+k*gap, [el,es]=fitLines(e[1],36,440,3,26);
     els.push([0.5+k*1.4,'rise',`<circle cx="110" cy="${y}" r="24" fill="${card}" stroke="${A}" stroke-width="10"/>`+box(160,y-58,520,gap-30,card,A)+`<text x="186" y="${y-12}" font-size="36" style="font-weight:800;fill:${K==='tech'?A:A}">${e[0]}</text>`+el.map((l,j)=>`<text x="186" y="${y+36+j*(es*1.25)}" font-size="${es}" style="font-weight:700;fill:${ink}">${l}</text>`).join('')]);});
   } else {
    bl.forEach((b,k)=>{const y=340+k*178, [bt,bs]=fitLines(b,40,460,3,28);
     els.push([0.5+k*0.9,'rise',box(50,y,620,150,card,A)+`<circle cx="120" cy="${y+75}" r="38" fill="${A}"/>`+T(120,y+89,String(k+1),40,'#fff')+bt.map((l,j)=>`<text x="185" y="${y+75+bs*0.35+(j-(bt.length-1)/2)*bs*1.25}" font-size="${bs}" style="font-weight:700;fill:${ink}">${l}</text>`).join('')]);});
    els.push([0.5+bl.length*0.9,'pop',shapeS(m,360,Math.min(960,340+bl.length*178+140),bl.length>2?0.8:1.2)]);
   }
  }
  return {els};
 }
 if(B.crime){
  const paper='#F3EBD8', ink='#1D1A16';
  const [cl,cs]=fitLines(hl,58,560,5,36); const lh=cs*1.3;
  const top=320+Math.max(0,(5-cl.length))*lh*0.35;
  let tape='<g transform="rotate(-3 360 160)"><rect x="-40" y="128" width="800" height="54" fill="#F2B705"/>';
  for(let x=-40;x<760;x+=46)tape+=`<path d="M${x} 128 h18 l-14 12 h-18z M${x} 170 h18 l-14 12 h-18z" fill="#111"/>`;
  tape+=T(360,167,'क्राइम डायरी',34,'#111')+'</g>';
  els.push([0,'fade',tape]);
  els.push([0.1,'drop',`<g><path d="M48 262 v-34 a16 16 0 0 1 16 -16 h300 l34 50z" fill="#C9A66B"/><rect x="40" y="258" width="640" height="560" rx="18" fill="#C9A66B"/><rect x="56" y="274" width="608" height="528" rx="8" fill="${paper}"/></g>`+(sc.meta?T(205,248,sc.meta,sc.meta.length>24?20:24,ink):'')]);
  els.push([0.45,'rise',LINES(360,top+60,cl,cs,ink,lh)]);
  if(sc.num)els.push([0.75,'pop',`<g transform="rotate(-8 590 300)"><rect x="516" y="272" width="150" height="56" rx="10" fill="${B.accent}"/>${T(591,310,'ख़बर '+sc.num+'/'+sc.total,28,'#fff')}</g>`]);
  els.push([0.9,'pop',`<circle cx="360" cy="950" r="112" fill="${paper}" opacity="0.12"/>`+shapeS(m,360,950,1.0)]);
  return {els};
 }
 if(sc.kind==='title'){
  els.push([0,'fade',ground(1000)]);
  els.push([0.15,'rise',LINES(360,250,L,fs,B.title,fs*1.15)]);
  els.push([0.7,'pop',shapeS(m,360,640+(L.length>2?60:0),1.55)]);
  if(bl[0])els.push([1.5,'pop',pill(360,1010,560,bl[0],C.c2,'#fff',34)]);
 } else if(sc.kind==='stat'){
  const v=(sc.stat&&sc.stat.value)||hl, lb=(sc.stat&&sc.stat.label)||'';
  els.push([0,'fade',T(360,190,hl&&sc.stat?hl:'',54,B.title)]);
  const [vl,vs]=fitLines(v,170,600,1,70);
  els.push([0.4,'pop',`<g><rect x="60" y="300" width="600" height="300" rx="40" fill="${C.c1}" ${stroke}/>${T(360,300+190,vl[0],vs,'#fff')}</g>`]);
  const [ll,ls]=fitLines(lb,48,600,2,32);
  els.push([1.1,'rise',LINES(360,690,ll,ls,C.ink,ls*1.2)]);
  els.push([1.6,'pop',shape(m,360,930)]);
  } else if(sc.kind==='myth'){
  const dv=/[\u0900-\u097F]/.test(hl), LM=dv?'मिथक':'MYTH', LT=dv?'सच':'FACT';
  const [ml,ms]=fitLines(hl,54,560,3,34), [tl,ts]=fitLines(bl[0]||'',52,560,3,34);
  const iconX=(cx,cy)=>`<path d="M${cx-17} ${cy-17} L${cx+17} ${cy+17} M${cx+17} ${cy-17} L${cx-17} ${cy+17}" fill="none" stroke="#fff" stroke-width="12" stroke-linecap="round"/>`;
  const iconOK=(cx,cy)=>`<path d="M${cx-22} ${cy} l16 18 l30 -36" fill="none" stroke="#fff" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/>`;
  els.push([0,'pop',`<g><rect x="40" y="130" width="640" height="400" rx="34" fill="#fff" ${stroke}/><path d="M40 164 a34 34 0 0 1 34 -34 H646 a34 34 0 0 1 34 34 V214 H40Z" fill="#C0392B" ${stroke}/>${iconX(110,172)}${T(380,190,LM,48,'#fff')}</g>`]);
  els.push([0.35,'rise',LINES(360,325,ml,ms,B.title,ms*1.22)]);
  els.push([2.3,'pop',`<g><rect x="40" y="580" width="640" height="440" rx="34" fill="#fff" ${stroke}/><path d="M40 614 a34 34 0 0 1 34 -34 H646 a34 34 0 0 1 34 34 V664 H40Z" fill="#2E7D4F" ${stroke}/>${iconOK(110,622)}${T(380,640,LT,48,'#fff')}</g>`]);
  els.push([2.6,'rise',LINES(360,775,tl,ts,B.title,ts*1.22)]);
} else if(sc.kind==='news'){
  const [nl,ns]=fitLines(hl,64,620,5,38);const lh=ns*1.28;
  const oy=sc.num?120:0;
  if(sc.num)els.push([0,'pop',NUMB(sc.num,360,200)]);
  if(D.meta&&!sc.num)els.push([0,'fade',pill(360,176,Math.min(640,60+D.meta.length*22),D.meta,C.c2,'#fff',30)]);
  els.push([0.15,'rise',LINES(360,290+oy,nl,ns,B.title,lh)]);
  const my=Math.min(1000,290+oy+nl.length*lh+190);
  els.push([0.7,'pop',shapeS(m,360,my+30,1.3)]);
  els.push([0.9,'rise',person(120,1060,C.c3,1.2)]);els.push([1.1,'rise',person(600,1060,C.c4,1.2)]);
 } else if(sc.kind==='quote'){
  els.push([0,'fade',T(120,330,'“',300,C.c2)]);
  els.push([0.3,'rise',LINES(360,470,L,Math.min(fs,70),B.title,80)]);
  bl.slice(0,1).forEach(b=>els.push([1.2,'rise',T(360,470+L.length*80+40,'— '+b,40,C.c2,'s')]));
  els.push([1.4,'pop',shape(m,360,900)]);
 } else { // point
  els.push([0,'fade',ground(980)]);
  els.push([0.1,'rise',LINES(360,200,L,fs,B.title,fs*1.15)]);
  els.push([0.6,'pop',shape(m,360,560)]);
  if(!bl.length){els.push([0.8,'rise',person(150,980,C.c3,1.4)]);els.push([1.0,'rise',person(580,980,C.c4,1.4)]);}
  bl.forEach((b,k)=>{const [bb,bs]=fitLines(b,38,560,1,26);els.push([1.5+k*0.9,'pop',pill(360,800+k*88,600,bb[0],[C.c1,C.c2,C.c3][k-3*Math.floor(k/3)],'#fff',bs)])});
 }
 return {els};
}
const SC=build();
// ---- ब्रांड-चौखटा ----
const logoImg=B.logo_url?`<image href="${B.logo_url}" x="26" y="28" width="72" height="72"/>`:`<g><circle cx="62" cy="64" r="36" fill="${B.bar}"/>${T(62,76,B.mono,30,B.accent)}</g>`;
function chrome(t){
 const pr=Math.min(1,t/D.dur);
 let s=`<g>${logoImg}<text x="112" y="58" font-size="25" style="font-weight:800;fill:${B.title}">${B.name}</text><text x="112" y="88" font-size="20" style="font-weight:700;fill:${B.sub}">${B.tag}</text></g>`;
 // कैप्शन
 let cur=D.caps[0]||[0,['']];for(const c of D.caps){if(t>=c[0])cur=c}
 const show=D.caps.length>0&&t>=D.caps[0][0];
 if(show&&!SC.outro){s+=`<rect x="36" y="1086" width="648" height="150" rx="26" fill="${B.bar}"/><rect x="36" y="1086" width="648" height="8" rx="4" fill="${B.accent}"/>`;
  cur[1].slice(0,2).forEach((l,k)=>{s+=`<text class="s" x="360" y="${1148+k*54}" font-size="34" style="fill:#fff">${l}</text>`})}
 s+=`<text x="360" y="1262" class="s" font-size="22" style="fill:${B.sub}">${B.foot}</text>`;
 s+=`<rect x="0" y="0" width="720" height="14" fill="${B.dot}"/><rect x="0" y="0" width="${720*pr}" height="14" fill="${B.accent}"/>`;
 return s;
}
function outro(t){
 const p=ease(t/0.8);
 let s=`<rect width="720" height="1280" fill="${B.endbg}"/><rect x="24" y="24" width="672" height="1232" rx="30" fill="none" stroke="${B.accent}" stroke-width="6"/>`;
 s+=`<g opacity="${p}"><circle cx="360" cy="330" r="150" fill="#F3E9D8"/>`+(B.logo_url?`<image href="${B.logo_url}" x="230" y="200" width="260" height="260"/>`:T(360,372,B.mono,120,B.bar))+`</g>`;
 s+=`<g opacity="${ease((t-0.4)/0.6)}">${T(360,590,B.name,50,B.accent)}${T(360,650,B.full.length>26?B.full:B.full,30,'#F3E9D8','s')}${B.line?T(360,730,B.line,44,'#fff'):''}</g>`;
 s+=`<g opacity="${ease((t-1.0)/0.6)}">${B.endline?T(360,830,B.endline,28,'#F3E9D8','s'):''}${B.endline2?T(360,872,B.endline2,28,'#F3E9D8','s'):''}`;
 s+=(B.site?`<rect x="110" y="930" width="500" height="72" rx="36" fill="${B.accent}"/>${T(360,980,B.site,34,'#fff')}`:'')+(B.follow?T(360,1090,B.follow,34,'#F3E9D8','s'):'')+`</g>`;
 return s;
}
function fx(e,t){const [st,kind,svg,bob]=e;const p=(t-st)/0.55;if(p<=0)return '';let o=Math.min(1,p*1.6),tr='';
 if(kind==='pop'){const k=back(p);tr=`transform:scale(${Math.max(0.01,k)})`}
 else if(kind==='rise'){tr=`transform:translateY(${(1-ease(p))*60}px)`}
 else if(kind==='drop'){tr=`transform:translateY(${-(1-ease(p))*160}px)`}
 const b=bob&&p>1?`translateY(${Math.sin((t-st)*4)*6}px)`:'';
 return `<g class="e" style="opacity:${o};${tr?tr+' '+b:(b?'transform:'+b:'')}">${svg}</g>`}
function render(t){
 const sc=document.getElementById('scene'),ch=document.getElementById('chrome');
 if(SC.outro){sc.innerHTML='';ch.innerHTML=outro(t);return}
 sc.innerHTML=SC.els.map(e=>fx(e,t)).join('');
 ch.innerHTML=chrome(t);
}
window.render=render;render(0);
</script></body></html>"""


def _html(brand: dict, data: dict, path: str, brand_logo_url: str) -> None:
    b = dict(brand)
    b["logo_url"] = brand_logo_url
    page = PAGE % {"F": "file://" + FONTS, "bg": b["bg"], "dot": b["dot"],
                   "brand": json.dumps(b, ensure_ascii=False), "data": json.dumps(data, ensure_ascii=False)}
    if brand.get("sketch"):   # स्टिक-फ़िगर कहानी शैली (sketch.py)
        import sketch
        page = sketch.inject(page, "file://" + FONTS)
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)


def _logo_url(brand: dict) -> str:
    p = brand.get("logo_abs") or ""
    return ("file://" + p) if p and os.path.exists(p) else ""


class Renderer:
    """एक ब्राउज़र खोलकर कई दृश्य रेंडर करता है (with ब्लॉक में)।"""

    def __init__(self, work: str):
        self.work = work

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        try:
            self.browser = self._pw.chromium.launch(channel="chrome", args=["--allow-file-access-from-files"])
        except Exception:  # noqa: BLE001
            try:
                self.browser = self._pw.chromium.launch(args=["--allow-file-access-from-files"])
            except Exception:  # noqa: BLE001
                subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
                self.browser = self._pw.chromium.launch(args=["--allow-file-access-from-files"])
        self.page = self.browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=SCALE)
        return self

    def __exit__(self, *a):
        try:
            self.browser.close()
        finally:
            self._pw.stop()

    def scene(self, brand: dict, sc: dict, i: int, lead: float, dur: float, out: str, still_at=None) -> None:
        """दृश्य sc का मौन वीडियो out (mp4) में; still_at=सेकंड हो तो सिर्फ़ उस पल का JPEG out में।"""
        data = {"sc": sc, "i": i, "dur": dur, "motif": sc.get("motif") or pick_motif(sc, i), "art": sc.get("art"),
                "meta": sc.get("meta") or "",
                "caps": [[round(t, 3), ln] for t, ln in caption_pages(sc.get("narration") or "", lead, dur)] if sc.get("narration") else []}
        hp = os.path.join(self.work, f"f2d_{i}.html")
        _html(brand, data, hp, _logo_url(brand))
        self.page.goto("file://" + hp)
        self.page.wait_for_function("document.fonts.ready.then(()=>true)")
        if brand.get("sketch"):
            self.page.wait_for_function("window.__sketchReady===true")
        if still_at is not None:
            self.page.evaluate(f"render({still_at})")
            self.page.screenshot(path=out, type="jpeg", quality=92)
            return
        n = max(1, int(round(dur * FPS)))
        tmp = out[:-4] + ".tmp.mp4"
        pr = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS),
                               "-i", "-", *strips.scene_args(n / FPS), "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p", tmp],
                              stdin=subprocess.PIPE)
        try:
            for k in range(n):
                self.page.evaluate(f"render({k / FPS:.4f})")
                pr.stdin.write(self.page.screenshot(type="jpeg", quality=90))
            pr.stdin.close()
            if pr.wait() != 0:
                raise RuntimeError("ffmpeg विफल (flat2d दृश्य)")
        except BrokenPipeError:
            raise RuntimeError("ffmpeg बीच में बंद हुआ (flat2d दृश्य)")
        os.replace(tmp, out)


def _ff(*a):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *map(str, a)], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg विफल: " + (r.stderr or "")[-600:])


def render_flat2d(job: dict, brand: dict, out_path: str, audio_path, music_path, durs: list, crf: int = 23) -> float:
    """ख़बर (hook + lines) → एनिमेटेड सपाट वीडियो। durs = [शीर्षक, हर पंक्ति..., अंतिम कार्ड] सेकंड।"""
    import tempfile
    lines = [l for l in job.get("lines", []) if l.strip()][:6]
    b = brand_from(brand)
    style = str(job.get("template") or "").split("_", 1)[0]
    if style in ("sketch", "chalk"):
        b["sketch"] = style
    meta = " · ".join(x for x in (str(job.get("tag") or "").strip(), str(job.get("date") or "").strip()) if x)
    scenes = [{"kind": "title", "headline": str(job.get("hook") or ""), "bullets": [meta] if meta else [], "narration": ""}]
    ctx = str(job.get("hook") or "")
    tpl = str(job.get("template") or "")
    import re as _re
    def _strip_lab(t):
        return _re.sub(r"^\s*(मिथक|सच|myth|fact)\s*[:：\-–]\s*", "", t.strip(), flags=_re.I)
    for k, l in enumerate(lines):
        if (tpl == "flat2d_myth" or "sketch" in b) and "|" in l:   # "मिथक | सच" जोड़ी वाली पंक्ति
            a, b = l.split("|", 1)
            scenes.append({"kind": "myth", "headline": _strip_lab(a), "bullets": [_strip_lab(b)], "narration": "", "ctx": ctx})
        else:
            sc_ = {"kind": "news", "headline": l, "meta": meta, "narration": "", "ctx": ctx}
            if tpl == "flat2d_list3" and k < 3:
                sc_["num"] = k + 1
            scenes.append(sc_)
    scenes.append({"kind": "outro", "headline": "", "bullets": [], "narration": ""})
    if lines and crime_video.is_crime(job):
        scenes = crime_video.scenes(job, scenes)
        b["endline"] = crime_video.NOTE
        b.update(crime=1, bg="#14181F", dot="#262D39", title="#F4EFE3", sub="#C9C2B2", bar="#07090C", endbg="#14181F")
        inner = scenes[:-1]
        for n, sc in enumerate(inner, 1):
            sc.update(kind="news" if n > 1 else "title", meta=meta, num=n, total=len(inner))
            # अपराध की ख़बर में सिर्फ़ वस्तु वाले चित्र (लोग नहीं)
            h = sc.get("headline") or ""
            sc["motif"] = next((m for m, rx in (("vehicle", r"वाहन|बाइक|दोपहिया|कार |ट्रक|सड़क|दुर्घटना|टक्कर"),
                                               ("phone", r"मोबाइल|फ़ोन|फोन|ऑनलाइन|साइबर|ओटीपी"),
                                               ("money", r"₹|रुपय|राशि|नकद|बैंक|ठगी|जुआ|सट्टा")) if re.search(rx, h)), "shield")
            if sc["motif"] == "shield":   # टिक वाली ढाल की जगह ताला
                sc["art"] = crime_video.LOCK
    # हर पंक्ति के अर्थ से मेल खाता चित्र (AI कुंजी हो तो); वरना मानक आइकन
    try:
        import illustrate
        _art = illustrate.scene_art([{"text": "" if sc["kind"] == "outro" else (sc["headline"] + (" — " + sc["bullets"][0] if sc.get("bullets") and sc["kind"] == "myth" else ""))} for sc in scenes], str(job.get("hook") or ""))
        for sc, a in zip(scenes, _art):
            if a:
                sc["art"] = a
    except Exception as e:
        print("चित्र बनाने में दिक़्क़त:", str(e)[:100])
    assert len(durs) == len(scenes), f"durations {len(durs)} != scenes {len(scenes)}"
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        with Renderer(tmp) as R:
            for i, (sc, d) in enumerate(zip(scenes, durs)):
                f = os.path.join(tmp, f"s{i}.mp4")
                R.scene(b, sc, i, 0.0, float(d), f)
                files.append(f)
        lst = os.path.join(tmp, "l.txt")
        with open(lst, "w") as fh:
            fh.write("".join(f"file '{x}'\n" for x in files))
        vid = os.path.join(tmp, "v.mp4")
        _ff("-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", vid)
        total = float(sum(durs))
        cmd = ["-i", vid]
        fc, ins = [], []
        n = 1
        if audio_path:
            cmd += ["-i", audio_path]
            fc.append(f"[{n}:a]aformat=sample_rates=44100:channel_layouts=stereo,adelay=300:all=1[v]")
            ins.append("[v]")
            n += 1
        if music_path and os.path.exists(music_path):
            cmd += ["-stream_loop", "-1", "-i", music_path]
            vol = 0.10 if audio_path else 0.5
            fc.append(f"[{n}:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={vol}[m]")
            ins.append("[m]")
            n += 1
        tmpo = out_path[:-4] + ".tmp.mp4"
        if ins:
            mix = "".join(ins) + f"amix=inputs={len(ins)}:duration=longest:normalize=0,afade=t=out:st={max(0.0, total - 1.2):.2f}:d=1.2[a]"
            _ff(*cmd, "-filter_complex", ";".join(fc + [mix]), "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
                "-t", f"{total:.3f}", "-movflags", "+faststart", tmpo)
        else:
            _ff("-i", vid, "-c", "copy", "-movflags", "+faststart", tmpo)
        os.replace(tmpo, out_path)
    return total
