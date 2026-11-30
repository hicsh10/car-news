#!/usr/bin/env python3
"""진단용: GitHub 서버에서 원문 주소 확인·기사 요약문·번역기 동작 여부를 점검해 diag/result.json에 저장."""
import json
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from html import unescape

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
out = {"decode": [], "og": [], "feeds": [], "translate": {}}


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.geturl(), r.read()


def og_desc(html):
    for pat in (r'<meta[^>]+property=["\']og:description["\'][^>]+content=["\']([^"\']+)',
                r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:description',
                r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']+)'):
        m = re.search(pat, html, re.I)
        if m:
            return unescape(m.group(1)).strip()
    return None


# 1) 구글 뉴스 링크 → 원문 주소
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "googlenewsdecoder"], check=False)
news = json.load(open("news.json", encoding="utf-8"))
items = news["categories"]["global"]
try:
    from googlenewsdecoder import gnewsdecoder
except Exception as e:
    gnewsdecoder = None
    out["decode_import_error"] = repr(e)

for it in items:
    rec = {"source": it["source"], "gnews": it["link"][:80]}
    if gnewsdecoder:
        try:
            r = gnewsdecoder(it["link"], interval=1)
            u = r.get("decoded_url") or ""
            rec["ok"] = u.startswith("http") and "news.google.com" not in u
            rec["url"] = u or r.get("message")
            rec["raw_keys"] = list(r.keys())
        except Exception as e:
            rec["ok"] = False
            rec["url"] = repr(e)[:200]
    out["decode"].append(rec)
    # 2) 원문 페이지의 요약문(og:description)
    if rec.get("ok"):
        try:
            final, body = get(rec["url"])
            html = body.decode("utf-8", "ignore")
            d = og_desc(html)
            ps = [re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", "", p))).strip() for p in re.findall(r"<p[^>]*>(.*?)</p>", html, re.S)]
            ps = [p for p in ps if len(p) > 80][:2]
            out["og"].append({"source": it["source"], "status": "ok", "len": len(d or ""), "desc": (d or "")[:300], "p": [p[:200] for p in ps]})
        except Exception as e:
            out["og"].append({"source": it["source"], "status": repr(e)[:120]})

# 3) 매체 RSS 직접 받기
FEEDS = {
    "CNBC Autos": "https://www.cnbc.com/id/10000101/device/rss/rss.html",
    "Electrek": "https://electrek.co/feed/",
    "InsideEVs": "https://insideevs.com/rss/news/all/",
    "Motor1": "https://www.motor1.com/rss/news/all/",
    "Carscoops": "https://www.carscoops.com/feed/",
    "TechCrunch Transportation": "https://techcrunch.com/category/transportation/feed/",
    "The Verge Transportation": "https://www.theverge.com/rss/transportation/index.xml",
    "Autoblog": "https://www.autoblog.com/rss.xml",
    "Automotive News Europe": "https://europe.autonews.com/rss.xml",
    "Electrive": "https://www.electrive.com/feed/",
    "Autocar": "https://www.autocar.co.uk/rss",
    "Reuters (google proxy)": "https://news.google.com/rss/search?q=site:reuters.com+automaker&hl=en-US&gl=US&ceid=US:en",
}
for name, url in FEEDS.items():
    try:
        _, body = get(url)
        txt = body.decode("utf-8", "ignore")
        n = len(re.findall(r"<item[\s>]|<entry[\s>]", txt))
        m = re.search(r"<description>(.*?)</description>|<summary[^>]*>(.*?)</summary>", txt.split("<item", 1)[-1] if "<item" in txt else txt.split("<entry", 1)[-1], re.S)
        desc = unescape(re.sub(r"<[^>]+>|<!\[CDATA\[|\]\]>", " ", (m.group(1) or m.group(2)) if m else ""))
        desc = re.sub(r"\s+", " ", unescape(desc)).strip()
        out["feeds"].append({"name": name, "items": n, "desc_len": len(desc), "desc": desc[:200]})
    except Exception as e:
        out["feeds"].append({"name": name, "error": repr(e)[:120]})

# 4) 번역기 점검
SAMPLE = "Toyota plans to launch a new hybrid SUV in Europe next year as demand for electrified vehicles grows."
TRANS = {
    "google_gtx": "https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=ko&dt=t&q=",
    "google_clients5": "https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl=en&tl=ko&q=",
    "google_mobile": "https://translate.google.com/m?sl=en&tl=ko&q=",
    "mymemory": "https://api.mymemory.translated.net/get?langpair=en|ko&q=",
}
for name, base in TRANS.items():
    try:
        _, body = get(base + urllib.parse.quote(SAMPLE))
        txt = body.decode("utf-8", "ignore")
        if name == "google_mobile":
            m = re.search(r'class="result-container">(.*?)</div>', txt, re.S)
            txt = unescape(m.group(1)) if m else txt[:150]
        out["translate"][name] = {"ok": bool(re.search(r"[가-힣]", txt)), "sample": txt[:200]}
    except Exception as e:
        out["translate"][name] = {"ok": False, "error": repr(e)[:150]}
    time.sleep(1)

try:
    qs = "&".join("q=" + urllib.parse.quote(x) for x in [SAMPLE, "Stellantis shows Ram Rampage in Europe."])
    _, body = get("https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl=en&tl=ko&" + qs)
    out["translate"]["clients5_batch"] = {"ok": True, "sample": body.decode("utf-8")[:300]}
except Exception as e:
    out["translate"]["clients5_batch"] = {"ok": False, "error": repr(e)[:150]}
json.dump(out, open("diag/result.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(json.dumps(out, ensure_ascii=False)[:3000])
