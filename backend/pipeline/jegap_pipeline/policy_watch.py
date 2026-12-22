"""정책 발표 알림: 정부 · 서울시 공식 보도자료 제목에서 부동산 정책을 골라 디스코드로 (v4-design 2-2, 2026-12-23).

    python policy_watch.py [--days 8]      # DISCORD_WEBHOOK_URL이 없으면 화면에만

- 매주 목요일 GitHub Actions(policy-watch.yml)가 돌린다. 원문을 보고 정책 CSV를 고치는 것은 사람 — 금요일 판부터 반영
- 국토부는 게시판이 둘: 보도자료(m_71)와 참고 · 설명(m_72). 2026-12-18 토허 연장은 m_72에만 있었다
- 금융위 RSS는 503, 국토부 RSS는 최근 10건뿐이라 목록 페이지를 읽는다 (2026-12-23)
- 제목만 본다. "비상경제장관회의 개최"처럼 제목에 내용이 없는 발표는 못 잡는다
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import os
import re
import sys
import time
from collections.abc import Callable

import requests

Post = tuple[str, str, str]  # 날짜, 제목, 주소
# 모델 입력과 정책 화면을 바꾸는 것 — 맨 위에 따로 보여 준다
FIRST = re.compile(
    r"규제지역|조정대상|투기과열|투기지역|토지거래|토허|LTV|DSR|담보대출|주담대|전세대출|가계대출|가계부채"
    r"|공시가|종부세|종합부동산|양도세|양도소득|취득세|재산세|지방세|세제개편"
)
REST = re.compile(r"부동산|주택|재건축|재개발|정비사업|정비구역|신속통합|모아타운|택지|신도시|임대|전세|월세|청약|분양|입주|매물|집값")
DROP = re.compile(r"^\s*\[(설명|해명)|동정\]|피해자|관리단지|실태조사|화재")


def wanted(title: str) -> bool:
    return bool(FIRST.search(title) or REST.search(title)) and not DROP.search(title)


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<!\[CDATA\[|\]\]>|<[^>]+>", " ", s))).strip()


def day(s: str) -> str:
    """'2026-12-22 …' · 'Tue, 22 Dec 2026 …' · '화, 22 12월 2026 …' → YYYY-MM-DD."""
    if m := re.search(r"\d{4}-\d\d-\d\d", s):
        return m[0]
    d, mon, y = re.search(r"(\d{1,2}) (\w+) (\d{4})", s).groups()
    n = int(mon[:-1]) if mon.endswith("월") else "JanFebMarAprMayJunJulAugSepOctNovDec".index(mon.title()[:3]) // 3 + 1
    return f"{y}-{n:02d}-{int(d):02d}"


def molit(t: str, board: str) -> list[Post]:
    found = re.findall(r'<a href="dtl\.jsp\?[^"]*?id=(\d+)"[^>]*>(.*?)</a>.*?class="bd_date">([\d-]+)<', t, re.S)
    return [(d, clean(a), f"https://www.molit.go.kr/USR/NEWS/{board}/dtl.jsp?id={i}") for i, a, d in found]


def fsc(t: str) -> list[Post]:
    out = []
    for block in t.split('<div class="count">')[1:]:
        a = re.search(r'href="/no010101/(\d+).*?>([^<>]*)</a>', block, re.S)
        out.append((day(re.search(r'class="day">(.*?)<', block, re.S)[1]), clean(a[2]), f"https://www.fsc.go.kr/no010101/{a[1]}"))
    return out


def rss(t: str) -> list[Post]:
    def tag(name: str, item: str) -> str:
        m = re.search(rf"<{name}>(.*?)</{name}>", item, re.S)
        return clean(m[1]) if m else ""

    return [(day(tag("pubDate", x)), tag("title", x), tag("link", x)) for x in t.split("<item>")[1:]]


def get(url: str) -> str:
    for i in range(3):
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
            r.raise_for_status()
            r.encoding = "utf-8"
            return r.text
        except requests.RequestException:
            if i == 2:
                raise
            time.sleep(5)
    raise AssertionError


def one_feed(url: str) -> Callable[[int], list[Post]]:
    return lambda n: rss(get(url)) if n == 1 else []


SOURCES: dict[str, Callable[[int], list[Post]]] = {
    "국토부 보도자료": lambda n: molit(get(f"https://www.molit.go.kr/USR/NEWS/m_71/lst.jsp?lcmspage={n}"), "m_71"),
    "국토부 참고": lambda n: molit(get(f"https://www.molit.go.kr/USR/NEWS/m_72/lst.jsp?lcmspage={n}"), "m_72"),
    "금융위": lambda n: fsc(get(f"https://www.fsc.go.kr/no010101?curPage={n}")),
    "재경부": one_feed("https://www.moef.go.kr/com/detailRssTagService.do?bbsId=MOSFBBS_000000000028"),
    "행안부": one_feed("https://www.mois.go.kr/gpms/view/jsp/rss/rss.jsp?ctxCd=1012"),
    "서울시": lambda n: rss(get(f"https://seoulboard.seoul.go.kr/rss/RSSGenerator?bbsNo=158&page={n}")),
}


def since(page: Callable[[int], list[Post]], start: dt.date) -> list[Post]:
    out: list[Post] = []
    for n in range(1, 21):
        posts = page(n)
        if n == 1 and not posts:
            raise RuntimeError("글이 하나도 없음 — 게시판 모양이 바뀐 듯")
        out += [p for p in posts if p[0] >= start.isoformat()]
        if not posts or min(p[0] for p in posts) < start.isoformat():
            break
    return out


def report(sources: dict[str, Callable[[int], list[Post]]], start: dt.date) -> tuple[str, list[str]]:
    first, rest, failed = [], [], []
    for name, page in sources.items():
        try:
            hits = [p for p in since(page, start) if wanted(p[1])]
        except Exception as e:  # noqa: BLE001 — 한 곳이 막혀도 나머지는 알린다
            print(f"{name}: {type(e).__name__} {e}", file=sys.stderr)
            failed.append(name)
            continue
        for d, t, u in dict.fromkeys(hits):
            (first if FIRST.search(t) else rest).append(f"- {d[5:]} [{name}] {t} <{u}>")
    head = [f"**제값 정책 발표 {len(first) + len(rest)}건** ({start:%m-%d}부터) — 규제 · 세금 · 대출이 바뀌었으면 정책표를 고쳐 주세요"]
    if failed:
        head.append(f"⚠️ 못 읽은 곳: {', '.join(failed)} — 직접 확인해 주세요")
    if first:
        head += [f"**먼저 볼 것 {len(first)}건 (규제 · 세금 · 대출)**", *first]
    if rest:
        head += [f"**그 밖 {len(rest)}건**", *rest]
    return "\n".join(head), failed


def parts(text: str, size: int = 1900) -> list[str]:
    """디스코드 한 글 2,000자 제한에 맞춰 줄 단위로 나눈다."""
    out = [""]
    for line in text.split("\n"):
        if out[-1] and len(out[-1]) + 1 + len(line) > size:
            out.append("")
        out[-1] += ("\n" if out[-1] else "") + line[:size]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=8, help="며칠 치 (매주 돌리므로 하루 겹치게)")
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
    text, failed = report(SOURCES, today - dt.timedelta(days=ap.parse_args().days))
    print(text)
    if url := os.environ.get("DISCORD_WEBHOOK_URL"):
        for p in parts(text):
            r = requests.post(url, json={"content": p, "allowed_mentions": {"parse": []}}, timeout=15)
            if not r.ok:
                sys.exit(f"디스코드 알림 실패: {r.status_code}")  # 주소가 로그에 남지 않게 상태 코드만
            time.sleep(1)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
