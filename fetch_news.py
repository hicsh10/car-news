#!/usr/bin/env python3
"""자동차 뉴스 수집기.

Google 뉴스 RSS에서 국내 10개, 해외 10개 자동차 뉴스를 모아 news.json으로 저장합니다.
- 구글 뉴스 링크를 언론사 원문 주소로 바꿔 저장합니다(공유할 때도 원문 주소).
- 해외 기사는 제목과 요약을 한국어로 번역해 저장합니다.
  요약은 Bing 뉴스에 실린 기사 요약문, 없으면 기사 페이지의 요약문(og:description)을 씁니다.
- 한 번 처리한 기사는 cache.json에 저장해 다음 실행 때 다시 처리하지 않습니다.
GitHub Actions가 매시간 실행합니다.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape

KST = timezone(timedelta(hours=9))
MAX_AGE_HOURS = 48
PER_CATEGORY = 10
GLOBAL_CANDIDATES = 30      # 요약이 있는 해외 기사를 우선 고르기 위해 더 많이 살펴봄
CACHE_SIZE = 400
CACHE_VERSION = 2
# 구매 가이드·리뷰·특집 같은 상시 정보성 기사 주소
SKIP_URL = re.compile(r"/(features?|reviews?|deals?|shopping|buyers?-guide|gear|gallery|photos?|videos?)/", re.I)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

KO = {"hl": "ko", "gl": "KR", "ceid": "KR:ko", "lang": "ko"}
EN = {"hl": "en-US", "gl": "US", "ceid": "US:en", "lang": "en"}

# 카테고리별 검색어. 앞에 있는 검색어일수록 먼저 뽑힙니다.
FEEDS = {
    "domestic": [
        ("현대차 OR 기아 OR 제네시스", KO),
        ("자동차 업계", KO),
        ("전기차 OR 자율주행 OR 배터리", KO),
        ("수입차 OR 신차 OR 완성차", KO),
    ],
    # 해외는 신뢰도 높은 매체 위주로 검색
    "global": [
        ("automaker OR carmaker site:reuters.com", EN),
        ("automaker OR carmaker OR autos site:cnbc.com OR site:bloomberg.com OR site:apnews.com", EN),
        ("electric vehicle OR EV site:electrek.co OR site:insideevs.com OR site:theverge.com OR site:techcrunch.com", EN),
        ("automaker OR carmaker site:autonews.com OR site:caranddriver.com OR site:motor1.com", EN),
        ("automaker OR carmaker", EN),
    ],
}

# 할인·광고성·상시 정보성 기사 제외
EXCLUDE = re.compile(
    r"할인|프로모션|이벤트|특가|쿠폰|혜택|\[포토\]|\[광고\]|\[인사\]|\[부고\]|\[게시판\]"
    r"|lease deal|best deals|coupon|who owns|every major|^\d+ (best|cheapest|most)|news roundup|weekly"
    r"|^why |here's why|reasons why|things to know|tips for|prepper|horoscope"
    r"|powerwall|shopping|buyer'?s guide|gift guide|deals? on|for sale\b|giveaway",
    re.I)

# 품질이 낮은 집계 사이트
BLOCK_SOURCES = {"biggo finance", "biggo"}

# 해외 기사는 제목에 자동차 관련 단어가 있어야 채택
AUTO_EN = re.compile(
    r"\b(cars?|auto(s|maker|makers|motive)?|carmakers?|vehicles?|EVs?|electric (cars?|vans?|trucks?|SUVs?)|hybrid|PHEV|trucks?|SUVs?|sedan|pickup"
    r"|motors?|driving|driverless|self-driving|robotaxis?|autonomous|recalls?|dealers?|dealerships?"
    r"|charging|chargers?|UAW|Tesla|Toyota|Lexus|Honda|Nissan|Mazda|Subaru|Suzuki|Mitsubishi"
    r"|Hyundai|Kia|Genesis|Volkswagen|VW|Audi|Porsche|BMW|Mercedes|Daimler|Volvo|Polestar|Stellantis|Jeep|Ram|Fiat"
    r"|Peugeot|Renault|Ford|GM|General Motors|Chevrolet|Cadillac|GMC|Rivian|Lucid|Scout|BYD|Geely|Nio|XPeng|Li Auto"
    r"|Xiaomi EV|Zeekr|Leapmotor|Waymo|Zoox|Ferrari|Lamborghini|Maserati|Bentley|Jaguar|Land Rover|Tata Motors|Mahindra"
    r"|Formula 1|F1|NASCAR)\b", re.I)

# 같은 기사 판별에서 제외할 흔한 단어 (회사명·업계 용어)
COMMON_TOKENS = set("""
현대차 현대자동차 기아 제네시스 현대차그룹 자동차 전기차 완성차 수입차 신차 하이브리드 자율주행 배터리 판매 출시 공개
국내 해외 글로벌 미국 중국 유럽 일본 독일 인도 정부 업계 시장 기업 그룹 테슬라 토요타 도요타 혼다 BMW 벤츠 폭스바겐
BYD 포드 GM 르노 KGM 쉐보레 차량 모델 브랜드 올해 내년 지난달 이번 역대 최대 최초 판매량 실적 투자 공장 생산 수출
자동차업계 자동차산업 부품업계 완성차업계 배터리업계 하이브리드차 플러그인 친환경차 중국산 중국차 일본차 한국산 미국산
유럽산 점유율 승부수 오토쇼 la오토쇼 인프라 충전소 충전기 재생에너지 catl lg엔솔 삼성sdi sk온 lg에너지솔루션 현대모비스
ceo 대표 사장 사장단 인사 위기 위기의 프리미엄 가속화 본격 전망 시장 정책 규제 관세 보조금 세액공제 점검 분석 단독
르포 사설 칼럼 이슈 동향 종합 영상 포토 현대차가 현대차는 현대차의 기아가 정부가 업계가 차차차 시대 가동률 수요
suv sdv mpv 수익성 맞춤형 아이오닉 한국 현대글로비스 현대위아 현대로템 현대제철 현대오토에버 기아차 테슬라발 전동화
""".split()) | {"la오토쇼", "catl", "lg엔솔", "삼성sdi", "sk온", "ceo"}


def feed_url(query, p):
    q = urllib.parse.quote(f"{query} when:2d")
    return f"https://news.google.com/rss/search?q={q}&hl={p['hl']}&gl={p['gl']}&ceid={p['ceid']}"


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,ko;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# ---------------------------------------------------------------- 번역
def _clients5(text, getter):
    url = ("https://clients5.google.com/translate_a/t?client=dict-chrome-ex&sl=en&tl=ko&q="
           + urllib.parse.quote(text))
    data = json.loads(getter(url))
    while isinstance(data, list) and data and isinstance(data[0], list):
        data = data[0]
    return (data[0] if isinstance(data, list) else str(data)).strip()


def _gtx(text, getter):
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=ko&dt=t&q="
           + urllib.parse.quote(text))
    data = json.loads(getter(url))
    return "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()


def _mymemory(text, getter):
    url = ("https://api.mymemory.translated.net/get?langpair=en|ko&q=" + urllib.parse.quote(text[:480]))
    email = os.environ.get("MYMEMORY_EMAIL", "").strip()  # 설정하면 하루 번역 한도 증가
    if email:
        url += "&de=" + urllib.parse.quote(email)
    data = json.loads(getter(url))
    if int(data.get("responseStatus", 0)) != 200:
        raise RuntimeError(data.get("responseDetails") or data.get("responseStatus"))
    return unescape(data["responseData"]["translatedText"]).strip()


TRANSLATORS = (("google", _clients5), ("mymemory", _mymemory), ("google-gtx", _gtx))


def translate_ko(text, getter=http_get, errors=None):
    """영어를 한국어로 번역. 여러 번역기를 차례로 시도하고, 모두 실패하면 None."""
    if not text:
        return None
    for name, fn in TRANSLATORS:
        try:
            out = unescape(fn(text, getter) or "")
            if out and re.search(r"[가-힣]", out):
                return out
            raise RuntimeError("한국어 결과 없음")
        except Exception as e:
            if errors is not None and len(errors) < 8:
                errors.append(f"번역({name}): {type(e).__name__} {e}"[:200])
    return None


# ---------------------------------------------------------------- 원문 주소·요약
_decoder = None


def _load_decoder():
    """구글 뉴스 링크 → 원문 주소 변환기(googlenewsdecoder). 없으면 설치를 시도."""
    global _decoder
    if _decoder is not None:
        return _decoder
    try:
        from googlenewsdecoder import gnewsdecoder
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "googlenewsdecoder"],
                       check=False, capture_output=True)
        try:
            from googlenewsdecoder import gnewsdecoder
        except ImportError:
            gnewsdecoder = False
    _decoder = gnewsdecoder
    return _decoder


def decode_link(link):
    """구글 뉴스 링크면 원문 주소로 바꿈. 실패하면 None."""
    if "news.google.com" not in link:
        return link
    dec = _load_decoder()
    if not dec:
        return None
    try:
        r = dec(link, interval=1)
        url = r.get("decoded_url") or ""
        if url.startswith("http") and "news.google.com" not in url:
            return url
    except Exception:
        pass
    return None


def clean_text(s, limit=420):
    s = re.sub(r"<[^>]+>", " ", unescape(unescape(s or "")))
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0] + " …"
    s = re.sub(r"\s*(\.\.\.|…)$", " …", s)
    return s


DATELINE = re.compile(
    r"^.{0,160}?\((?:Reuters|AP|AFP|Bloomberg|Xinhua)\)\s*[-–—]+\s*"          # MILAN, Nov 30 (Reuters) -
    r"|^By [A-Z][^.]{0,120}?(?=[A-Z][A-Z]+)"                                     # By 기자 이름
    r"|^[A-Z][A-Z .'/-]{2,40},\s*[A-Z][a-z]{2,8}\.?\s+\d{1,2}\s*[-–—:]\s*"   # DETROIT, Nov. 30 -
)


def clean_summary(s):
    if not s:
        return s
    prev = None
    while prev != s:
        prev = s
        s = DATELINE.sub("", s, count=1).strip()
    return s if len(s) >= 40 else None


def similarity(a, b):
    x, y = bigrams(a), bigrams(b)
    return len(x & y) / len(x | y) if x and y else 0.0


def bing_summary(title, getter=http_get):
    """Bing 뉴스에서 같은 기사를 찾아 요약문과 원문 주소를 돌려줌."""
    url = ("https://www.bing.com/news/search?format=rss&cc=US&setlang=en-US&mkt=en-US&q="
           + urllib.parse.quote(title))
    raw = getter(url).decode("utf-8", "ignore").lstrip("﻿ \r\n")
    if not raw.startswith(("<?xml", "<rss")):
        return None, None  # 피드 대신 웹페이지가 온 경우: 기사 페이지 요약문으로 대신함
    raw = re.sub(r"&(?!(amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)", "&amp;", raw)  # 깨진 & 고치기
    root = ET.fromstring(raw)
    best, best_sim = None, 0.0
    for it in root.iter("item"):
        sim = similarity(title, it.findtext("title") or "")
        if sim > best_sim:
            best, best_sim = it, sim
    if best is None or best_sim < 0.5:
        return None, None
    link = best.findtext("link") or ""
    real = urllib.parse.parse_qs(urllib.parse.urlparse(link).query).get("url", [None])[0]
    desc = clean_text(best.findtext("description"))
    return (desc if len(desc) >= 40 else None), real


def page_summary(url, getter=http_get):
    """기사 페이지의 요약문(og:description 등)."""
    html = getter(url).decode("utf-8", "ignore")[:400000]
    metas = {}
    for tag in re.findall(r"<meta\b[^>]*>", html, re.I):
        attrs = dict((k.lower(), v) for k, _, v in re.findall(r'([\w:-]+)\s*=\s*(["\'])(.*?)\2', tag, re.S))
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        if key and "content" in attrs:
            metas.setdefault(key, attrs["content"])
    for key in ("og:description", "twitter:description", "description"):
        d = clean_text(metas.get(key, ""))
        if len(d) >= 40:
            return d
    return None


# ---------------------------------------------------------------- 제목 정리·중복 판별
def clean_title(title, source):
    title = unescape(title or "").strip()
    src = (source or "").strip().lower()
    while True:
        m = re.search(r"\s+[-–|]\s*([^-–|]*)$", title)
        tail = m.group(1).strip().lower() if m else None
        if m and (not tail or (src and (tail == src or (len(tail) >= 3 and (tail in src or src in tail))))):
            title = title[: m.start()].strip()
        else:
            break
    # "제목 | 뉴스 | 회사명" 처럼 사이트 이름이 붙은 경우
    if " | " in title:
        head = title.split(" | ")[0].strip()
        if len(head) >= 15:
            title = head
    return title


def bigrams(title):
    s = re.sub(r"[\W_]+", "", title.lower())
    return {s[i:i + 2] for i in range(len(s) - 1)}


JOSA = ("으로", "에서", "까지", "부터", "에게", "로", "와", "과", "의", "도", "가", "이", "는", "은", "을", "를", "에", "서")


def key_tokens(title):
    """같은 사건을 가리키는 고유 단어(모델명·고유명사 등). 흔한 업계 용어·연도·월은 제외."""
    out = set()
    for t in re.findall(r"[가-힣A-Za-z0-9]+", title):
        t = t.lower()
        for j in JOSA:  # 조사 떼기 (전기차로 → 전기차)
            if len(t) - len(j) >= 2 and t.endswith(j) and t[: -len(j)] in COMMON_TOKENS:
                t = t[: -len(j)]
                break
        if (len(t) < 3 or t in COMMON_TOKENS or t.isdigit()
                or re.fullmatch(r"\d+(년|월|분기|q|년까지|년엔|년에|월엔)", t)):
            continue
        out.add(t)
    return out


def dup_index(title, seen):
    """같은 기사로 보이는 seen 항목의 번호, 없으면 -1.
    제목 글자가 60% 이상 겹치거나, 흔치 않은 고유 단어를 함께 쓰면 같은 기사로 판단."""
    b = bigrams(title)
    if not b:
        return -2
    hangul = bool(re.search(r"[가-힣]", title))
    toks = key_tokens(title)
    for i, (ob, otoks) in enumerate(seen):
        if len(b & ob) / len(b | ob) >= 0.6:
            return i
        # 한국어 제목끼리만: 고유 단어(모델명 등)를 같이 쓰고 글자도 어느 정도 겹치면 같은 사건
        if hangul and otoks is not None and toks & otoks and len(b & ob) / len(b | ob) >= 0.1:
            return i
    return -1


def is_dup(title, seen):
    return dup_index(title, seen) != -1


EN_COMMON = set("""
this that with from into over after amid about their they them what when will would could should says said
than more most just also have been being were your new news first year years week month today report reports
car cars auto autos automaker automakers carmaker carmakers vehicle vehicles electric hybrid plugin plug-in
truck trucks pickup sales market price prices plant plants factory production model models launch launches
tesla toyota honda nissan ford general motors stellantis volkswagen hyundai mercedes-benz mercedes porsche
audi volvo china chinese europe european india japan japanese korea korean america american canada mexico
global industry company companies maker makers billion million percent plans plan deal deals
""".split())


def story_tokens(title):
    """같은 사건 판별용 핵심 단어 (한국어는 key_tokens, 영어는 흔하지 않은 단어)."""
    if re.search(r"[가-힣]", title):
        return key_tokens(title)
    return {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", title) if w.lower() not in EN_COMMON}


def same_story(a, b):
    """보도 언론 수를 셀 때 쓰는 엄격한 기준: 제목이 많이 겹치거나, 핵심 단어를 2개 이상 같이 씀."""
    x, y = bigrams(a), bigrams(b)
    j = len(x & y) / len(x | y) if x and y else 0
    shared = story_tokens(a) & story_tokens(b)
    return j >= 0.45 or (len(shared) >= 2 and j >= 0.15) or (len(shared) >= 1 and j >= 0.3)


def parse_feed(xml_bytes, category, lang):
    items = []
    root = ET.fromstring(xml_bytes)
    for it in root.iter("item"):
        src_el = it.find("source")
        source = (src_el.text or "").strip() if src_el is not None else ""
        title = clean_title(it.findtext("title"), source)
        link = (it.findtext("link") or "").strip()
        pub = it.findtext("pubDate")
        if not title or not link or not pub:
            continue
        try:
            dt = parsedate_to_datetime(pub)
        except (TypeError, ValueError):
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        items.append({
            "title": title,
            "link": link,
            "gnews": link,
            "source": source,
            "published": dt.astimezone(KST).isoformat(),
            "category": category,
            "lang": lang,
        })
    return items


# ---------------------------------------------------------------- 기사 보강
def enrich(item, cache, getter, errors, decode=decode_link):
    """원문 주소, (해외) 한국어 제목·요약을 채움. 처리 결과는 cache에 저장."""
    key = item["gnews"]
    c = cache.get(key)
    if c is None:
        c = {"t": datetime.now(KST).isoformat(), "v": CACHE_VERSION}
        real = decode(key)
        if item["lang"] == "en":
            summary = None
            try:
                summary, bing_url = bing_summary(item["title"], getter)
                real = real or bing_url
            except Exception as e:
                if len(errors) < 8:
                    errors.append(f"요약(bing): {type(e).__name__} {e}"[:200])
            if not summary and real:
                try:
                    summary = page_summary(real, getter)
                except Exception:
                    pass
            summary = clean_summary(summary)
            c["summary_en"] = summary
            c["title_ko"] = translate_ko(item["title"], getter, errors)
            c["summary_ko"] = translate_ko(summary, getter, errors) if summary else None
            time.sleep(0.3)
        c["url"] = real
        cache[key] = c
    else:
        # 지난번 번역이 실패했으면 다시 시도
        if item["lang"] == "en" and not c.get("title_ko"):
            c["title_ko"] = translate_ko(item["title"], getter, errors)
        if item["lang"] == "en" and c.get("summary_en") and not c.get("summary_ko"):
            c["summary_ko"] = translate_ko(c["summary_en"], getter, errors)
    if c.get("url"):
        item["link"] = c["url"]
    if item["lang"] == "en":
        item["title_ko"] = c.get("title_ko") or item["title"]
        item["translated"] = bool(c.get("title_ko"))
        if c.get("summary_ko"):
            item["summary_ko"] = c["summary_ko"]
        ai = c.get("ai")  # summarize.py가 만든 AI 한국어 제목·핵심 요약
        if ai and ai.get("title"):
            item["title_ko"], item["translated"] = ai["title"], True
            if ai.get("points"):
                item["points"] = ai["points"]
    return item


def _usable(item, cutoff):
    return not (EXCLUDE.search(item["title"])
                or item["source"].strip().lower() in BLOCK_SOURCES
                or (item["lang"] == "en" and not AUTO_EN.search(item["title"]))
                or datetime.fromisoformat(item["published"]) < cutoff)


def _cover(owner, item):
    """같은 사건을 다룬 언론사 수 세기."""
    owner.setdefault("_srcs", {owner["source"]}).add(item["source"])


def select(queues, seen, cutoff, limit, owners=None):
    """각 검색어 결과(구글 뉴스 중요도 순)를 번갈아 가며 뽑음.
    owners가 주어지면 같은 사건을 다룬 다른 언론사 기사도 세어 둠(주요 기사 판단용)."""
    owners = [None] * len(seen) if owners is None else owners
    picked = []
    while len(picked) < limit and any(queues):
        for q in queues:
            while q:
                item = q.pop(0)
                if not _usable(item, cutoff):
                    continue
                idx = dup_index(item["title"], seen)
                if idx == -1:  # 표현이 다른 같은 사건(주로 영어 기사)
                    idx = next((i for i, o in enumerate(owners)
                                if o is not None and same_story(o["title"], item["title"])), -1)
                if idx >= 0 and owners[idx] is not None and same_story(owners[idx]["title"], item["title"]):
                    _cover(owners[idx], item)
                if idx != -1:
                    continue
                kt = key_tokens(item["title"]) if re.search(r"[가-힣]", item["title"]) else None
                seen.append((bigrams(item["title"]), kt))
                owners.append(item)
                picked.append(item)
                break
            if len(picked) >= limit:
                break
    # 뽑고 남은 기사 중 같은 사건을 다룬 기사도 셈
    for q in queues:
        for item in q:
            if _usable(item, cutoff):
                for o in owners:
                    if o is not None and same_story(o["title"], item["title"]):
                        _cover(o, item)
                        break
    return picked


# ---------------------------------------------------------------- 회사·주제 태그
COMPANIES = [
    ("현대차", r"현대차(?!그룹)|현대자동차|\bHyundai\b"), ("현대차그룹", r"현대차그룹|현대자동차그룹"),
    ("기아", r"기아자동차|기아차|(?<![가-힣])기아(?![가-힣]{2})|\bKia\b"), ("제네시스", r"제네시스|\bGenesis\b"),
    ("현대모비스", r"현대모비스|모비스|Mobis"), ("테슬라", r"테슬라|\bTesla\b"), ("BYD", r"\bBYD\b|비야디"),
    ("도요타", r"도요타|토요타|렉서스|\bToyota\b|\bLexus\b"), ("혼다", r"혼다|\bHonda\b"),
    ("닛산", r"닛산|\bNissan\b"), ("폭스바겐", r"폭스바겐|\bVolkswagen\b|\bVW\b"),
    ("아우디", r"아우디|\bAudi\b"), ("포르쉐", r"포르쉐|\bPorsche\b"), ("BMW", r"\bBMW\b"),
    ("벤츠", r"벤츠|메르세데스|\bMercedes"), ("볼보", r"볼보|\bVolvo\b"),
    ("스텔란티스", r"스텔란티스|\bStellantis\b|(?<![가-힣])지프|\bJeep\b|\bRam\b"),
    ("GM", r"\bGM\b|제너럴모터스|\bGeneral Motors\b|쉐보레|\bChevrolet\b|캐딜락|\bCadillac\b"),
    ("포드", r"(?<![가-힣])포드|\bFord\b"), ("르노", r"르노|\bRenault\b"), ("KGM", r"\bKGM\b|KG모빌리티"),
    ("리비안", r"리비안|\bRivian\b"), ("루시드", r"루시드|\bLucid\b"), ("샤오미", r"샤오미|\bXiaomi\b"),
    ("지리", r"지리자동차|지커|\bGeely\b|\bZeekr\b"), ("체리", r"체리자동차|\bChery\b"),
    ("니오", r"니오|\bNio\b"), ("GAC", r"\bGAC\b|광저우자동차|광치"), ("SAIC", r"\bSAIC\b|상하이자동차|상하이차"),
    ("창청", r"창청|\bGreat Wall\b|\bGWM\b"), ("둥펑", r"둥펑|\bDongfeng\b"), ("창안", r"창안|\bChangan\b"),
    ("리오토", r"리오토|\bLi Auto\b"), ("링파오", r"링파오|\bLeapmotor\b"), ("타타", r"타타모터스|\bTata Motors\b"),
    ("마힌드라", r"마힌드라|\bMahindra\b"), ("마쓰다", r"마쓰다|마즈다|\bMazda\b"), ("스바루", r"스바루|\bSubaru\b"),
    ("스즈키", r"스즈키|\bSuzuki\b"), ("미쓰비시", r"미쓰비시|\bMitsubishi\b"), ("재규어랜드로버", r"재규어|랜드로버|\bJaguar\b|\bLand Rover\b|\bJLR\b"), ("샤오펑", r"샤오펑|\bXPeng\b"), ("웨이모", r"웨이모|\bWaymo\b"),
    ("CATL", r"\bCATL\b"), ("LG엔솔", r"LG엔솔|LG에너지솔루션|LG Energy"), ("삼성SDI", r"삼성SDI|Samsung SDI"),
    ("SK온", r"SK온|SK On\b"), ("엔비디아", r"엔비디아|\bNvidia\b"),
]
# 영문 단어 경계: 'GAC가', 'BYD는'처럼 한국어 조사가 바로 붙어도 찾도록 영문·숫자만 경계로 봄
_ASCII_B = r"(?:(?<![A-Za-z0-9])(?=[A-Za-z0-9])|(?<=[A-Za-z0-9])(?![A-Za-z0-9]))"


def _rx(pat, flags=re.I):
    return re.compile(pat.replace(r"\b", _ASCII_B), flags)


COMPANY_RE = [(name, _rx(pat, re.I if "Hyundai" not in pat else 0)) for name, pat in COMPANIES]

TOPICS = [
    ("정책·규제", r"관세|규제|보조금|세액공제|세이프가드|정부|법안|국회|의회|무역|쿼터|\btariffs?\b|regulat|\bpolicy\b|subsid|\bban\b|\bEU\b|유럽연합|\bquotas?\b|\bimports?\b|수입 제한"),
    ("실적·판매", r"판매|실적|영업이익|매출|점유율|수출|적자|흑자|출고|계약|시세|가격|\bsales\b|earnings|profit|revenue|market share|quarter|deliveries"),
    ("인사·경영", r"인사|사장|부회장|\bCEO\b|대표이사|노조|구조조정|감축|정리해고|희망퇴직|layoffs?|job cuts|\bunion\b|workforce|인수|합병|merger|acqui"),
    ("자율주행·SW", r"자율주행|\bSDV\b|로보택시|소프트웨어|\bAI\b|autonomous|robotaxi|self-driving|software|\bFSD\b"),
    ("전기차·배터리", r"전기차|배터리|충전|\bEVs?\b|electric|battery|batteries|charging|PHEV|하이브리드|hybrid|수소"),
    ("생산·공장", r"공장|생산|양산|\bplants?\b|factory|production|assembly"),
    ("신차·제품", r"신차|출시|공개|선보|디자인|부분변경|완전변경|launch|unveil|debut|reveal|\bnew\b"),
    ("로봇·모빌리티", r"로봇|robot|모빌리티|\bUAM\b"),
]
TOPIC_RE = [(name, _rx(pat)) for name, pat in TOPICS]


def tag(item):
    """회사 이름 태그(최대 3개), 주제 라벨, 언론사 도메인(아이콘용)."""
    text = " ".join([item.get("title", ""), item.get("title_ko", "")] + list(item.get("points") or []))
    found = []
    for name, rx in COMPANY_RE:
        m = rx.search(text)
        if m:
            found.append((m.start(), name))
    names = []
    for _, n in sorted(found):
        if n == "현대차" and "현대차그룹" in names:
            continue
        if n not in names:
            names.append(n)
    item["companies"] = names[:3]
    head = " ".join([item.get("title", ""), item.get("title_ko", "")])
    item["topic"] = next((n for n, rx in TOPIC_RE if rx.search(head)), None) \
        or next((n for n, rx in TOPIC_RE if rx.search(text)), None)
    try:
        item["domain"] = urllib.parse.urlparse(item["link"]).netloc.lower().removeprefix("www.")
    except Exception:
        item["domain"] = ""
    item["coverage"] = len(item.pop("_srcs", None) or {item.get("source")})
    return item


def collect(getter=http_get, cache=None, decode=decode_link):
    cache = {} if cache is None else cache
    now = datetime.now(KST)
    cutoff = now - timedelta(hours=MAX_AGE_HOURS)
    seen = []
    owners = []
    result = {}
    errors = []
    for category, feeds in FEEDS.items():
        queues = []
        for query, p in feeds:
            try:
                queues.append(parse_feed(getter(feed_url(query, p)), category, p["lang"]))
            except Exception as e:  # 한 피드가 실패해도 나머지는 계속
                errors.append(f"{query}: {e}"[:200])
        if category == "global":
            cands = select(queues, seen, cutoff, GLOBAL_CANDIDATES, owners)
            for it in cands:
                enrich(it, cache, getter, errors, decode)
            cands = [x for x in cands if not SKIP_URL.search(x["link"])]
            # 한국어 요약이 있는 기사를 우선, 그다음 요약 없는 기사로 채움 (중요도 순서 유지)
            with_sum = [x for x in cands if x.get("summary_ko") or x.get("points")]
            without = [x for x in cands if not (x.get("summary_ko") or x.get("points"))]
            picked = (with_sum + without)[:PER_CATEGORY]
        else:
            picked = select(queues, seen, cutoff, PER_CATEGORY, owners)
            for it in picked:
                enrich(it, cache, getter, errors, decode)
        picked.sort(key=lambda x: x["published"], reverse=True)
        result[category] = [tag(x) for x in picked]
    for v in [x for x in owners if x is not None]:
        v.pop("_srcs", None)
    return {"updated": now.isoformat(), "categories": result, "errors": errors}


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def load_holidays(path="holidays.json"):
    """앱이 아침 알림을 쉬는 공휴일 목록."""
    return sorted(set(load_json(path, {}).get("dates", [])))


def trim_cache(cache):
    items = sorted(cache.items(), key=lambda kv: kv[1].get("t", ""), reverse=True)
    return dict(items[:CACHE_SIZE])


def main(out="news.json", cache_path="cache.json"):
    cache = {k: v for k, v in load_json(cache_path, {}).items() if v.get("v") == CACHE_VERSION}
    data = collect(cache=cache)
    data["holidays"] = load_holidays()
    total = sum(len(v) for v in data["categories"].values())
    if total == 0:
        # 수집이 전부 실패하면 기존 파일을 덮어쓰지 않음
        print("뉴스를 하나도 받지 못했습니다:", data["errors"], file=sys.stderr)
        sys.exit(1)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(trim_cache(cache), f, ensure_ascii=False, indent=0)
    g = data["categories"].get("global", [])
    counts = {k: len(v) for k, v in data["categories"].items()}
    print(f"저장 완료 {counts} · 해외 요약 {sum(1 for x in g if x.get('summary_ko'))}/{len(g)}"
          f" · 원문주소 {sum(1 for v in data['categories'].values() for x in v if 'news.google.com' not in x['link'])}/{total}"
          f" ({data['updated']})")
    if data["errors"]:
        print("일부 실패:", data["errors"])
        _annotate("warning", "일부 실패", " / ".join(data["errors"][:6]))


def _annotate(level, title, msg):
    """GitHub Actions 화면(및 공개 기록)에 원인을 남김."""
    msg = str(msg).replace("%", "%25").replace("\r", "").replace("\n", "%0A")[:1500]
    print(f"::{level} title={title}::{msg}")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except SystemExit as e:
        if e.code:
            _annotate("error", "수집 실패", "뉴스를 하나도 받지 못함 (구글 뉴스 접속 제한 가능성)")
        raise
    except Exception:
        import traceback
        _annotate("error", "수집 오류", traceback.format_exc()[-1400:])
        raise
