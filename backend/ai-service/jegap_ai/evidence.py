"""버튼 답의 재료 (ai-design 4-2 · 4-3): 분석 API 응답에서 만든다. 계산은 표기 바꾸기 · 반올림만.

- 왜 이 가격이에요? = 서버가 쓴 문장 (AI 없음, 사용자 결정 2026-12-15)
- 신혼부부에게 어때요? = Claude에 넘길 사실 JSON + 근거 칩
층을 안 주면 그 평형 층 목록의 가운데 (설계 12장 빌더 몫).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from .analysis import Analysis, Unavailable

UNKNOWN = ["대규모 점포까지 거리", "학원 수", "유치원", "어린이집", "소아과"]  # 1차는 서빙 표에 없음 (ai-design 4-3)
# 신혼부부 대출 · 청약은 링크로만 (ai-design 2장). 2026-12-14 확인: 두 주소 모두 200 (주택도시기금은 브라우저 User-Agent 필요)
LINKS = [{"name": "주택도시기금", "url": "https://nhuf.molit.go.kr/"}, {"name": "청약홈", "url": "https://www.applyhome.co.kr/"}]
# 판정 코드 → 말 (화면 copy.ts JUDGMENT와 같은 뜻)
PLACE = {
    "in_range": "예상 가격대 안에 있고",
    "slightly_high": "예상 가격대보다 조금 높고",
    "high": "예상 가격대보다 높고",
    "slightly_low": "예상 가격대보다 조금 낮고",
    "low": "예상 가격대보다 낮고",
}


@dataclass
class Evidence:
    question: str
    facts: dict
    chips: list[dict]
    version: str
    base_date: str
    floor: int
    pyeong: int = 0


def won(manwon: float) -> str:
    """만원 → '28억 4,939만' · '9,500만' · '30억' (화면과 같은 표기)."""
    v = int(round(manwon))
    eok, man = divmod(v, 10000)
    if eok and man:
        return f"{eok}억 {man:,}만"
    return f"{eok}억" if eok else f"{man:,}만"


def _pick_floor(fair: dict, floor: int | None) -> dict:
    floors = fair["floors"]
    if not floors:
        raise Unavailable("층별 예상 거래가가 없음")
    if floor is None:
        return floors[len(floors) // 2]
    for r in floors:
        if r["floor"] == floor:
            return r
    raise Unavailable(f"{floor}층 예상 거래가가 없음")


def _r1(x: float) -> float:
    return round(x, 1)


def asking_sentence(asking: int, judgment: str, diff_pct: float) -> str:
    d = _r1(diff_pct)
    diff = f"예상 거래가보다 {abs(d)}% {'높' if d > 0 else '낮'}습니다" if d else "예상 거래가와 거의 같습니다"
    return f"입력하신 매물 가격 {won(asking)}은 {PLACE[judgment]}, {diff}."


def change_text(gu: str, index_pct: float, adjust_pct: float) -> tuple[str, str]:
    i, m = _r1(index_pct), _r1(adjust_pct)
    moved = f"{abs(i)}% {'올랐' if i > 0 else '내려갔'}습니다" if i else "거의 변하지 않았습니다"
    adjusted = f"층과 단지 특성을 반영해 {abs(m)}%를 {'더했' if m > 0 else '뺐'}습니다" if m else "층과 단지 특성으로 더하거나 뺀 것은 거의 없습니다"
    return f"그 뒤 {gu} 집값은 {moved}", adjusted


def compare_sentence(a: Analysis, prof: dict, fair: dict) -> str:
    """같은 구의 비슷한 단지 한 곳과 사실 차이. 예상 거래가가 덜 정확한 집은 건너뛰고, 한쪽에 없는 값은 둘 다 뺀다."""
    for s in prof["similar"]["same_gu"][:3]:
        try:
            p = a.profile(s["complex_id"])
            other = a.fair_price(s["complex_id"], min(p["areas"], key=lambda m: abs(m - fair["area_m2"])))
            if not _pick_floor(other, None)["judgeable"]:
                continue
        except (Unavailable, ValueError):  # ValueError = 평형 목록이 비어 있음
            continue
        them, us = [won(other["value"])], [won(fair["value"])]
        for key, text in (("built_year", "{}년 준공"), ("households", "{:,}세대")):
            x, y = p["complex"].get(key), prof["complex"].get(key)
            if x and y:
                them.append(text.format(x))
                us.append(text.format(y))
        return (
            f"비교해 볼 만한 {p['complex']['name']}({other['area_m2']}㎡)는 3.3㎡(평)당 예상 거래가 {', '.join(them)}이고, "
            f"이 단지({fair['area_m2']}㎡)는 {', '.join(us)}입니다."
        )
    return ""


def _base(prof: dict, fair: dict) -> dict:
    c = prof["complex"]
    return {
        "complex": {"name": c["name"], "gu": c["gu"], "dong": c["dong"], "built_year": c["built_year"], "households": c["households"]},
        "area_m2": fair["area_m2"],
        "base_date": str(fair["base_date"]),
    }


def why_price(a: Analysis, cid: str, area: float, floor: int | None, asking: int | None) -> dict:
    """왜 이 가격이에요? AI는 계산 순서 · 가격대 안팎을 틀려서(ai-design 9-4) 서버가 쓴다."""
    prof, fair = a.profile(cid), a.fair_price(cid, area)
    row = _pick_floor(fair, floor)
    meta = {"cached": False, "version": fair["version"], "base_date": str(fair["base_date"])}
    if not row["judgeable"]:  # 참고용: 이유 문장만, 가격 숫자 없음 (ai-design 4-2)
        text = f"이 집은 비교하기 어려운 집이라 가격의 이유를 설명하기 어려워요. {row['reference_reason']}."
        return {"text": text, "chips": [{"label": "비교하기 어려운 이유", "value": row["reference_reason"], "target": "fair"}], **meta}

    price = won(row["fair_price"])
    chips = [
        {"label": "예상 거래가", "value": price, "target": "fair"},
        {"label": "같은 평형 최근 거래", "value": f"{len(a.trades(cid, area, 5)['trades'])}건", "target": "trades"},
    ]
    # 설명 4단계 (v4-design 6-3): 분석 API judge와 같은 식. 그 구 주간 지수가 없으면 단계를 만들 수 없다
    if row.get("last_price") is not None and row.get("last_price_adjusted") is not None:
        gu, index = prof["complex"]["gu"], math.expm1(row["index_change"]) * 100
        d = date.fromisoformat(str(fair["base_date"])) - timedelta(days=int(row["last_days"]))
        moved, adjusted = change_text(gu, index, (row["fair_price"] / row["last_price_adjusted"] - 1) * 100)
        # "계산에 쓴": 더 최근 거래(아직 계산 전 · 직거래)가 따로 있는 집이 11%쯤 된다 (400곳 중 43곳)
        text = f"계산에 쓴 마지막 거래는 {d.year}년 {d.month}월 {d.day}일 {int(row['last_floor'])}층, {won(row['last_price'])}입니다. "
        text += f"{moved}. {adjusted}. 그래서 예상 거래가는 {price}입니다."
        chips.append({"label": "구 집값 변화", "value": f"{_r1(index)}%", "target": "flow"})
    else:
        text = f"예상 거래가는 {price}입니다. 계산 과정을 나눠 보여 드릴 자료가 없습니다."
    text += f" 비슷한 집 10건 중 8건은 {won(row['range_low'])}에서 {won(row['range_high'])} 사이에 거래됐습니다."
    if compare := compare_sentence(a, prof, fair):
        text += " " + compare
    if asking is not None:
        j = a.judge(cid, fair["area_m2"], row["floor"], asking)
        text += " " + asking_sentence(asking, j["judgment"], j["diff_pct"])
    chips.append({"label": "비교해 볼 만한 단지", "value": f"{len(prof['similar']['same_gu'][:3])}곳", "target": "similar"})
    return {"text": text, "chips": chips, **meta}


def newlywed(a: Analysis, cid: str, area: float, floor: int | None) -> Evidence:
    prof, fair = a.profile(cid), a.fair_price(cid, area)
    row = _pick_floor(fair, floor)
    c = prof["complex"]
    fl = a.flow(c["gu"], 1)["weeks"]
    facts = {
        **_base(prof, fair),
        "assigned_school": c.get("assigned_school") or None,
        "assigned_school_m": round(c["assigned_school_m"]) if c.get("assigned_school_m") is not None else None,
        "nearest_school": c.get("elementary_school") or None,
        "nearest_school_m": round(c["elementary_m"]) if c.get("elementary_m") is not None else None,
        "station_exit_m": round(c["station_exit_m"]) if c.get("station_exit_m") is not None else None,
        "tags": [t.strip() for t in (c.get("tags") or "").split("·") if t.strip()],
        "areas": prof["areas"],
        "unknown": UNKNOWN,
        "links": LINKS,
    }
    if fl:
        facts["gu_sale_4w_pct"], facts["gu_week"] = _r1(fl[0]["sale_4w_pct"]), str(fl[0]["week"])
    chips = [{"label": "배정 초등학교", "value": facts["assigned_school"] or "자료 없음", "target": "school"}]
    if fl:
        chips.append({"label": "구 최근 4주 집값 변화", "value": f"{facts['gu_sale_4w_pct']}%", "target": "flow"})
    chips.append({"label": "평형", "value": f"{len(prof['areas'])}개", "target": "fair"})
    meta = dict(version=fair["version"], base_date=str(fair["base_date"]), floor=row["floor"], pyeong=fair["area_m2"])
    return Evidence("newlywed", facts, chips, **meta)
