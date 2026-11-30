#!/usr/bin/env python3
"""진단 3: Bing 뉴스 RSS의 기사 요약문 제공 여부."""
import json, re, urllib.parse, urllib.request
from html import unescape
import xml.etree.ElementTree as ET
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
out = {"bing": []}
for q in ["automaker", "electric vehicle", "Toyota OR Tesla OR BYD OR Volkswagen", "auto industry tariffs"]:
    url = "https://www.bing.com/news/search?format=rss&cc=US&setlang=en-US&mkt=en-US&qft=sortbydate%3d%221%22&q=" + urllib.parse.quote(q)
    rec = {"q": q}
    try:
        body = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=20).read()
        root = ET.fromstring(body)
        its = []
        for it in list(root.iter("item"))[:8]:
            link = it.findtext("link") or ""
            real = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("url", [link])[0]
            src = ""
            for ch in it:
                if ch.tag.endswith("Source"): src = ch.text
            its.append({"title": it.findtext("title"), "desc": unescape(it.findtext("description") or "")[:260],
                        "src": src, "date": it.findtext("pubDate"), "url": real[:100]})
        rec["n"] = len(list(root.iter("item"))); rec["items"] = its
    except Exception as e:
        rec["error"] = repr(e)[:200]
    out["bing"].append(rec)
json.dump(out, open("diag/result.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
