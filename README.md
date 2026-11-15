# NewsBot वीडियो-वर्कर (GitHub Actions, मुफ़्त)

यह वर्कर हर घंटे (सुबह 6:45 से रात 10:45 IST) चलता है:
1. लाइसेंस पैनल से उन ग्राहकों की सूची लेता है जिनके प्लान में वीडियो है
2. हर ग्राहक के NewsBot से 🎬 वाली ख़बरें लेता है (स्क्रिप्ट और आवाज़ वहीं बनती है)
3. 1080×1920 वीडियो (Shorts/Reels/Status) बनाकर वापस भेजता है → ग्राहक के Telegram पर पहुँचता है

ग्राहकों की AI, Telegram या Google keys कभी यहाँ नहीं आतीं।

## एक बार का सेटअप (15 मिनट)

1. **GitHub अकाउंट** (Global Vision IT के नाम से) → **New repository** → नाम `newsbot-videos` → **Private** चुनें।
   Private ज़रूरी है, क्योंकि Actions के लॉग में ग्राहकों के नाम दिखते हैं।
2. इस फ़ोल्डर की सारी फ़ाइलें उस repository में अपलोड करें (**Add file → Upload files**)।
   `.github/workflows/videos.yml` भी ज़रूर जाए। अगर ब्राउज़र छिपा फ़ोल्डर अपलोड न करे, तो
   **Add file → Create new file** में नाम `.github/workflows/videos.yml` लिखकर उसकी सामग्री पेस्ट करें।
3. **Settings → Secrets and variables → Actions → New repository secret**:

| नाम | मान |
|---|---|
| `PANEL_URL` | लाइसेंस पैनल का पता, जैसे `https://globalvisionit.in/newsbot-license` |
| `PANEL_WORKER_KEY` | पैनल के `config.php` वाला `worker_key` |
| `EXTRA_INSTANCES` | (वैकल्पिक) बिना लाइसेंस वाले इंस्टॉल, जैसे आपका 4th Column — नीचे देखें |

4. **Actions** टैब → workflow चालू करें → **NewsBot videos → Run workflow** से एक बार चलाकर लॉग देखें।

### आपका अपना 4th Column (मालिक मोड) जोड़ना
4th Column के `config.php` में `'video_token' => '…'` में कम से कम 32 अक्षर का random टोकन भरें, फिर
`EXTRA_INSTANCES` secret में:
```json
[{"name": "4th Column", "bot_url": "https://4thcolumn.m47.in/newsbot", "token": "वही टोकन"}]
```

## संगीत (वैकल्पिक)
`assets/music.mp3` नाम से कोई **लाइसेंस वाला** संगीत रखें (जैसे YouTube Audio Library का "No attribution
required" ट्रैक)। आवाज़ हो तो संगीत बहुत धीमा, बिना आवाज़ के थोड़ा तेज़ बजता है। फ़ाइल न हो तो
बिना आवाज़ वाले वीडियो शांत रहते हैं। फ़िल्मी या किसी और के गाने न लगाएँ — YouTube कॉपीराइट स्ट्राइक देता है।

## आवाज़ (वैकल्पिक, हर ग्राहक अपने यहाँ)
ग्राहक के `config.php` में `tts_api_key` (Google Cloud → Text-to-Speech API → API key) भरने पर
वीडियो में हिंदी आवाज़ आती है। Google की मासिक मुफ़्त सीमा के बाद थोड़ा शुल्क लगता है; इसके लिए
Google Cloud में billing चालू करनी पड़ती है। key न हो तो वीडियो टेक्स्ट + संगीत के साथ बनता है।

## GitHub के मुफ़्त मिनट
Private repository में हर महीने 2,000 मिनट मुफ़्त मिलते हैं। एक वीडियो में लगभग 0.5–1 मिनट,
और बिना काम वाले हर रन में लगभग 1 मिनट (सेटअप) लगता है — दिन के 17 रन ≈ 500 मिनट/माह।
यानी महीने में लगभग 1,000–2,500 वीडियो तक मुफ़्त सीमा में। उपयोग: **Settings → Billing → Usage**।
ज़्यादा ग्राहक हों तो workflow में रन कम करें (`cron` बदलें) या `MAX_TOTAL` बढ़ाएँ।

## फ़ाइलें
- `worker.py` — ग्राहकों से काम लेना, वीडियो भेजना
- `render.py` — वीडियो बनाना (Pillow + ffmpeg, हिंदी के लिए Mukta फ़ॉन्ट, OFL लाइसेंस)
- `.github/workflows/videos.yml` — समय-सारिणी

## अपने कंप्यूटर पर जाँच
```
pip install -r requirements.txt     # ffmpeg और libraqm भी चाहिए
python render.py sample.json out.mp4
```
`sample.json` का ढाँचा: `{"job": {"hook": "...", "lines": ["..."], "date": "...", "tag": "..."}, "brand": {"name": "...", "site": "...", "color": "#c0392b"}, "photo": "photo.jpg"}`
