import os, requests, base64
key=os.environ.get("GEMINI_API_KEY","").strip()
print("keylen", len(key), "parts", len(key.split(",")))
k=key.split(",")[0].strip()
r=requests.get("https://generativelanguage.googleapis.com/v1beta/models", headers={"x-goog-api-key":k}, timeout=30)
print("models", r.status_code, [m["name"] for m in r.json().get("models",[])][:40] if r.status_code==200 else r.text[:300])
for m in ("gemini-2.5-flash","gemini-2.0-flash","gemini-2.5-flash-lite","gemini-3-flash"):
    r=requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",headers={"x-goog-api-key":k},json={"contents":[{"parts":[{"text":"Say OK"}]}]},timeout=60)
    print(m, r.status_code, r.text[:200].replace("\n"," "))
