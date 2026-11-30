#!/usr/bin/env python3
"""해외 기사 AI 한국어 요약.

GitHub 서버에서 무료 공개 AI 모델(Qwen3 8B, Apache 2.0 라이선스)을 llama.cpp로 돌려,
기사 본문을 읽고 '자연스러운 한국어 제목 + 핵심 2~3줄'을 만듭니다.
- 작성자·날짜·발신지 같은 머리말은 넣지 않습니다.
- 결과는 cache.json에 저장해 같은 기사는 다시 요약하지 않습니다.
- 실패하면 기존 번역 요약을 그대로 둡니다.

사용법: python summarize.py <llama-server 경로> <모델 경로> [--dry 결과파일]
"""
import json
import re
import subprocess
import sys
import time
import urllib.request
from html import unescape

import fetch_news

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
PORT = 8089
AI_VERSION = 2   # 모델·지시문을 바꾸면 올려서 기존 요약을 다시 만듦
TIME_BUDGET = 20 * 60   # 한 번 실행에 최대 20분
MAX_TEXT = 3500
KO_TEXT = 1800          # AI에 넣을 한국어 번역 본문 길이

SYSTEM = "너는 한국 자동차 회사 임원을 위해 해외 자동차 뉴스를 한국어로 정리하는 편집자다."
PROMPT = """아래 기사(한국어 번역본)를 읽고 핵심만 정리해 JSON으로만 답하라.

규칙
- title: 기사 핵심을 담은 자연스러운 한국어 제목. 35자 이내. 번역투·물음표·감탄 표현 금지.
- points: 기사에서 가장 중요한 내용 2~3개. 각 항목은 한 문장, 70자 이내, '~했다/~한다/~이다'로 끝나는 간결한 문장.
  누가, 무엇을, 왜/얼마나를 우선 담는다. 숫자(대수·금액·비율·시점)가 있으면 살린다.
- 기사에 없는 내용은 절대 쓰지 않는다. 추측하지 않는다.
- 기자 이름, 작성 날짜, 발신 도시, 언론사 이름, '이 기사는' 같은 말은 쓰지 않는다.
- 회사·인물·차명은 기사 본문에 나온 한글 표기를 그대로 쓴다.

영어 원제: {title}
번역 제목: {title_ko}

기사 내용:
{text}"""

TITLE_PROMPT = """아래 영어 기사 제목을 한국 신문 기사 제목처럼 자연스러운 한국어로 옮겨 JSON으로만 답하라.
- 35자 이내, 번역투·물음표·'~습니다' 금지, 명사형 또는 '~했다'로 끝낸다.
- 제목에 없는 내용은 더하지 않는다. 회사·차명은 참고 번역의 한글 표기를 따른다.

영어 제목: {title}
참고 번역: {title_ko}"""

TITLE_SCHEMA = {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]}

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "points": {"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 3},
    },
    "required": ["title", "points"],
}


# ---------------------------------------------------------------- 기사 본문
def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def _clean(s):
    s = re.sub(r"<[^>]+>", " ", unescape(unescape(s or "")))
    return re.sub(r"\s+", " ", s).strip()


JUNK = re.compile(r"cookie|subscribe|newsletter|sign up|all rights reserved|©|advertisement|"
                  r"click here|follow us|read more|related:|getty images|photo:", re.I)


def article_text(url):
    """기사 본문. 구조화 데이터(articleBody) → 본문 문단 순으로 시도. 못 읽으면 None."""
    html = http_get(url)[:800000]
    for block in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html, re.S | re.I):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                body = d.get("articleBody")
                if isinstance(body, str) and len(body) > 300:
                    return _clean(body)[:MAX_TEXT]
                stack.extend(v for v in d.values() if isinstance(v, (dict, list)))
    paras = []
    for p in re.findall(r"<p\b[^>]*>(.*?)</p>", html, re.S | re.I):
        t = _clean(p)
        if len(t) >= 80 and re.search(r"[.!?\"”]$", t) and not JUNK.search(t):
            paras.append(t)
    text = " ".join(paras)
    return text[:MAX_TEXT] if len(text) > 300 else None


def translate_long(text):
    """본문 앞부분을 문장 단위로 나눠 한국어로 번역 (번역기는 fetch_news와 같은 것 사용)."""
    sents = re.split(r"(?<=[.!?\"”])\s+", text)
    chunks, cur = [], ""
    for s in sents:
        if len(cur) + len(s) > 1100 and cur:
            chunks.append(cur)
            cur = ""
        cur += s + " "
        if sum(map(len, chunks)) + len(cur) > KO_TEXT * 1.3:
            break
    if cur.strip():
        chunks.append(cur)
    out = []
    for ch in chunks:
        ko = fetch_news.translate_ko(ch.strip())
        if not ko:
            break
        out.append(ko)
        time.sleep(0.3)
    return " ".join(out)[:KO_TEXT] if out else None


# ---------------------------------------------------------------- AI 모델
def start_server(server, model):
    proc = subprocess.Popen(
        [server, "-m", model, "--port", str(PORT), "-c", "6144", "-t", "4", "-np", "1",
         "--temp", "0.2", "--jinja"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(180):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2) as r:
                if r.status == 200:
                    return proc
        except Exception:
            pass
        time.sleep(1)
    proc.kill()
    raise RuntimeError("AI 모델을 시작하지 못했습니다")


def ask(title, title_ko, text):
    """본문이 있으면 제목+핵심, 없으면(text=None) 제목만."""
    prompt = (PROMPT.format(title=title, title_ko=title_ko or title, text=text) if text
              else TITLE_PROMPT.format(title=title, title_ko=title_ko or title))
    schema = SCHEMA if text else TITLE_SCHEMA
    body = {
        "messages": [{"role": "system", "content": SYSTEM},
                     {"role": "user", "content": prompt}],
        "temperature": 0.2, "max_tokens": 400,
        "chat_template_kwargs": {"enable_thinking": False},  # 생각 과정 없이 바로 답 (Qwen3)
        "response_format": {"type": "json_schema", "json_schema": {"name": "summary", "schema": schema}},
    }
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as r:
        out = json.loads(r.read())["choices"][0]["message"]["content"] or ""
    out = re.sub(r"<think>.*?</think>", "", out, flags=re.S)
    m = re.search(r"\{.*\}", out, re.S)
    return json.loads(m.group(0) if m else out)


FOREIGN_SCRIPT = re.compile(r"[\u0600-\u06FF\u0E00-\u0E7F\u0400-\u04FF\u3040-\u30FF\u0590-\u05FF]")


def grounded(text, source):
    """요약에 나온 숫자가 원문(영어·번역)에 있는지. 지어낸 연도·수치를 걸러냄."""
    src = re.sub(r"[,\s]", "", source)
    for num in re.findall(r"\d[\d,.]*", text):
        n = num.replace(",", "").rstrip(".")
        if len(n) >= 2 and n not in src:
            return False
    return True


BYLINE = re.compile(r"(기자|작성자|로이터|블룸버그|AP통신|\(Reuters\)|\d{1,2}월 \d{1,2}일)")


def valid_title(ai, source=""):
    """제목만 다듬은 결과 검사."""
    title = (ai.get("title") or "").strip().strip('"')
    if (not title or not re.search(r"[가-힣]", title) or FOREIGN_SCRIPT.search(title)
            or title.endswith("습니다.") or (source and not grounded(title, source))):
        return None
    return {"title": title[:60], "points": [], "v": AI_VERSION}


def valid(ai, source=""):
    """한국어인지, 형식이 맞는지, 머리말·외국 문자·지어낸 숫자가 없는지 확인하고 다듬음."""
    title = (ai.get("title") or "").strip().strip('"')
    points = [re.sub(r"^(?:[-•·*]\s*|\d+[.)]\s+)", "", p.strip()).strip()
              for p in ai.get("points") or [] if isinstance(p, str)]
    points = [p for p in points if len(p) >= 8 and re.search(r"[가-힣]", p) and not BYLINE.search(p[:12])]
    points = list(dict.fromkeys(points))  # 같은 문장 반복 제거
    if not title or not re.search(r"[가-힣]", title) or len(points) < 2:
        return None
    if any(FOREIGN_SCRIPT.search(t) for t in [title] + points):
        return None
    if source and not all(grounded(t, source) for t in [title] + points):
        return None
    return {"title": title[:60], "points": points[:3], "v": AI_VERSION}


# ---------------------------------------------------------------- 실행
def main(server, model, dry_out=None):
    news = json.load(open("news.json", encoding="utf-8"))
    cache = json.load(open("cache.json", encoding="utf-8"))
    items = news["categories"].get("global", [])
    def need(x):
        c = cache.get(x.get("gnews", ""), {})
        return (c.get("ai") or {}).get("v") != AI_VERSION and c.get("ai_fail", 0) < 2
    todo = [x for x in items if need(x)]
    print(f"요약할 기사 {len(todo)}/{len(items)}")
    if not todo:
        return
    t0 = time.time()
    proc = start_server(server, model)
    print(f"모델 시작 {time.time() - t0:.0f}초")
    report = []
    try:
        for it in todo:
            if time.time() - t0 > TIME_BUDGET:
                print("시간 초과, 나머지는 다음 실행 때")
                break
            c = cache.setdefault(it["gnews"], {})
            src = "본문"
            try:
                text = article_text(it["link"])
            except Exception:
                text = None
            if not text:
                text, src = (c.get("summary_en") or ""), "요약문"
            if len(text) < 60:
                try:
                    text = fetch_news.bing_summary(it["title"])[0] or ""
                    src = "Bing 요약문"
                except Exception:
                    text = ""
            if len(text) < 60:
                # 내용이 없으면 제목만 자연스러운 한국어로 다듬음 (핵심 줄은 지어낼 위험이 있어 생략)
                try:
                    ai = valid_title(ask(it["title"], it.get("title_ko"), None), it["title"] + " " + (it.get("title_ko") or ""))
                except Exception:
                    ai = None
                if ai:
                    c["ai"] = ai
                    it["title_ko"], it["translated"] = ai["title"], True
                else:
                    c["ai_fail"] = c.get("ai_fail", 0) + 1
                report.append({"title": it["title"], "skip": "내용 부족 → 제목만", "ai": ai})
                continue
            t1 = time.time()
            ko = translate_long(text)
            if not ko:
                report.append({"title": it["title"], "skip": "번역 실패"})
                continue
            try:
                ai = valid(ask(it["title"], it.get("title_ko"), ko), text + " " + ko + " " + it["title"])
            except Exception as e:
                ai = None
                print("요약 실패:", it["title"][:50], e)
            report.append({"title": it["title"], "src": src, "chars": len(text), "ko_chars": len(ko),
                           "sec": round(time.time() - t1), "ai": ai})
            if not ai:
                c["ai_fail"] = c.get("ai_fail", 0) + 1
            if ai:
                c["ai"] = ai
                it["title_ko"], it["points"], it["translated"] = ai["title"], ai["points"], True
            print(f"[{src} {len(text)}자 {time.time() - t1:.0f}초] {it['title'][:50]} → {ai and ai['title']}")
    finally:
        proc.kill()
    if dry_out:
        json.dump(report, open(dry_out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return
    json.dump(news, open("news.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(cache, open("cache.json", "w", encoding="utf-8"), ensure_ascii=False, indent=0)


if __name__ == "__main__":
    args = sys.argv[1:]
    dry = args[args.index("--dry") + 1] if "--dry" in args else None
    main(args[0], args[1], dry)
