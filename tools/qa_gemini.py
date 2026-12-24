import glob, os, sys
sys.path.insert(0, os.getcwd())
import imgguard
os.makedirs("out", exist_ok=True)
rows = []
for f in sorted(glob.glob("tools/qa_inputs/*.jpg")):
    raw = imgguard._gemini(open(f, "rb").read())
    ok, why = imgguard.verdict(imgguard._json(raw)) if raw else (None, "no answer")
    rows.append(f"{os.path.basename(f)}\t{ok}\t{why}\t{(raw or '')[:300]!r}")
    print(rows[-1], flush=True)
print("DEAD", imgguard._DEAD)
open("out/gemini.txt", "w").write("\n".join(rows))
