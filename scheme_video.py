"""शासकीय योजना टेम्पलेट (flat 2D) — JSON से वीडियो।
चलाएँ: python scheme_video.py scheme_surya_ghar.json out.mp4
"""
import io, json, os, subprocess, sys, tempfile
import requests
from PIL import Image
import flat2d_news as F
import freevoice
from style_themes import THEMES

HERE = os.path.dirname(os.path.abspath(__file__))


# छत पर सोलर पैनल वाला घर (केंद्र 0,0)
_S = 'stroke="#2B2118" stroke-width="5" stroke-linejoin="round"'
SOLAR = (f'<circle cx="96" cy="-100" r="34" fill="#E9A03B" {_S}/>'
         f'<rect x="-100" y="6" width="200" height="104" fill="#E2DCCD" {_S}/>'
         f'<path d="M-130 8 L-70 -76 H70 L130 8 Z" fill="#6B241C" {_S}/>'
         f'<path d="M-82 -8 L-52 -62 H52 L82 -8 Z" fill="#2A6F97" {_S}/>'
         '<path d="M-67 -35 H67 M-17 -62 L-27 -8 M17 -62 L27 -8" stroke="#fff" stroke-width="4" fill="none"/>'
         '<rect x="-24" y="48" width="48" height="62" fill="#2B2118"/>')


def scenes_from(d):
    sc = [{"kind": "title", "headline": d["name"], "bullets": [d["tagline"]], "motif": d.get("motif", "vote"), "narration": d["intro_voice"]}]
    b = d.get("benefit") or {}
    if b.get("value"):
        sc.append({"kind": "stat", "headline": b["heading"], "stat": {"value": b["value"], "label": b["label"]}, "motif": "money", "narration": b["voice"]})
    for key, motif in (("amounts", "bolt"), ("eligibility", "people"), ("apply", "phone")):
        s = d.get(key) or {}
        if s.get("points"):   # स्रोत में जानकारी न हो तो दृश्य छोड़ें
            sc.append({"kind": "point", "headline": s["heading"], "bullets": s["points"], "motif": motif, "narration": s["voice"]})
    x = d.get("last_date") or {}
    if x.get("value"):
        sc.append({"kind": "stat", "headline": x["heading"], "stat": {"value": x["value"], "label": x["label"]}, "motif": "calendar", "narration": x["voice"]})
    sc.append({"kind": "outro", "headline": "", "narration": ""})
    if d.get("art") == "solar":
        for k in (0, 2):
            if k < len(sc) - 1:
                sc[k]["art"] = SOLAR
    return sc


def probe(p):
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p]))


def logo_path(ref, tmp):
    """brand.logo = रिपॉज़िटरी की फ़ाइल या वेबसाइट का https पता"""
    if not ref:
        return ""
    if ref.startswith("https://"):
        r = requests.get(ref, timeout=60, headers={"User-Agent": "NewsBot-VideoWorker/1.0"})
        r.raise_for_status()
        p = os.path.join(tmp, "logo.png")
        Image.open(io.BytesIO(r.content)).save(p)   # तस्वीर न हो तो यहीं रुकेगा
        print("लोगो:", Image.open(p).size)
        return p
    p = os.path.join(HERE, ref)
    if not os.path.exists(p):
        raise SystemExit("लोगो फ़ाइल नहीं मिली: " + ref)
    return p


def main(src, out):
    d = json.load(open(src, encoding="utf-8"))
    logo_dir = tempfile.mkdtemp()
    brand = F.brand_from(dict(d["brand"], logo_path=logo_path(d["brand"].get("logo"), logo_dir)))
    brand["full"] = d["brand"].get("full", "")
    brand["endline"], brand["endline2"] = d["source"], "जानकारी की तारीख़: " + d["checked_on"]
    if d.get("type"):   # अन्य शैलियाँ: दृश्य सीधे JSON से
        brand.update(THEMES[d["type"]], theme=d["type"], endbg=THEMES[d["type"]]["bar"])
        scenes = d["scenes"] + [{"kind": "outro", "headline": "", "narration": ""}]
    else:
        scenes = scenes_from(d)
    with tempfile.TemporaryDirectory() as tmp:
        clips = []
        # आवाज़ ब्राउज़र खुलने से पहले बनाएँ (edge-tts और Playwright एक साथ नहीं चलते)
        voices = {}
        for i, sc in enumerate(scenes):
            a = os.path.join(tmp, f"a{i}.mp3")
            if sc["narration"] and freevoice.make(sc["narration"], d.get("voice", "female"), a):
                voices[i] = a
        with F.Renderer(tmp) as R:
            for i, sc in enumerate(scenes):
                audio = voices.get(i)
                voiced = bool(audio)
                if voiced:
                    dur = probe(audio) + 0.6
                else:
                    dur = 4.0 if sc["kind"] == "outro" else max(4.5, len(sc["narration"]) / 13)
                silent = os.path.join(tmp, f"s{i}.mp4")
                R.scene(brand, sc, i, 0.25, dur, silent)
                clip = os.path.join(tmp, f"c{i}.mp4")
                src_a = ["-i", audio] if voiced else ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
                F._ff("-i", silent, *src_a, "-map", "0:v", "-map", "1:a", "-af", "adelay=250:all=1,apad", "-c:v", "copy",
                      "-c:a", "aac", "-ar", "44100", "-ac", "2", "-t", f"{dur:.3f}", clip)
                clips.append(clip)
        lst = os.path.join(tmp, "l.txt")
        open(lst, "w").write("".join(f"file '{c}'\n" for c in clips))
        joined = os.path.join(tmp, "j.mp4")
        F._ff("-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined)
        F._ff("-i", joined, "-stream_loop", "-1", "-i", os.path.join(HERE, "assets", "music.mp3"), "-filter_complex",
              "[1:a]volume=0.12[m];[0:a][m]amix=inputs=2:duration=first:normalize=0[a]",
              "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out)
    print("बना:", out, round(probe(out), 1), "सेकंड")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
