"""버튼 답의 재료 (ai-design 4-2 · 4-3): 분석 API 응답에서 만든다. 계산은 표기 바꾸기 · 반올림만.

- 왜 이 가격이에요? = 서버가 쓴 문장 (AI 없음, 사용자 결정 2026-12-15)
- 신혼부부에게 어때요? = 규칙으로 나눈 맞는 점 · 확인할 점. 지금은 서버 문장(newlywed_text), AI에 넘길 때도 같은 facts
층을 안 주면 그 평형 층 목록의 가운데 (설계 12장 빌더 몫).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from .analysis import Analysis, Unavailable, region

UNKNOWN = ["대규모 점포까지 거리", "학원 수", "유치원", "어린이집", "소아과"]  # 1차는 서빙 표에 없음 (ai-design 4-3)
# "신혼부부에게 어때요?"의 기준. 가깝다 = 화면 태그와 같은 값(apt-core tags). 멀다고 단점으로 말하지는 않는다
STATION_NEAR_M, SCHOOL_NEAR_M = 500, 300
MANAGED_MIN = 150  # 공동주택관리법 제2조제1항제2호 (의무관리대상의 최소 규모)
# 최저주거기준 별표 (국토해양부공고 제2011-490호, 2026-12-16 원문 확인). 개정 논의 중 — 바뀌면 여기만 고친다
MIN_SPACE = [("부부 두 사람", 26), ("부부와 자녀 1명", 36), ("부부와 자녀 2명", 43)]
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
    area: str = "seoul"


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
    adjusted = (
        f"층과 단지 특성, 최근 거래를 반영해 {abs(m)}%를 {'더했' if m > 0 else '뺐'}습니다"
        if m
        else "층과 단지 특성, 최근 거래로 더하거나 뺀 것은 거의 없습니다"
    )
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


def why_price(a: Analysis, cid: str, area: float, floor: int | None, asking: int | None) -> dict:
    """왜 이 가격이에요? AI는 계산 순서 · 가격대 안팎을 틀려서(ai-design 9-4) 서버가 쓴다."""
    prof, fair = a.apartment(cid), a.fair_price(cid, area)
    row = _pick_floor(fair, floor)
    meta = {"cached": False, "version": fair["version"], "base_date": str(fair["base_date"])}
    if not row["judgeable"]:  # 참고용: 이유 문장만, 가격 숫자 없음 (ai-design 4-2)
        text = f"이 집은 비교하기 어려운 집이라 가격의 이유를 설명하기 어려워요. {row['reference_reason']}."
        return {"text": text, "chips": [{"label": "비교하기 어려운 이유", "value": row["reference_reason"], "target": "fair"}], **meta}

    base = "" if floor is not None else f"층을 고르지 않으셔서 {row['floor']}층을 기준으로 말씀드릴게요. "  # 화면의 값은 층별 가운데 값이라 다르다
    price = won(row["fair_price"])
    chips = [
        {"label": "예상 거래가", "value": price, "target": "fair"},
        {"label": "같은 평형 최근 거래", "value": f"{len(a.trades(cid, area, 5)['trades'])}건", "target": "trades"},
    ]
    # 설명 4단계 (v4-design 6-3): 분석 API judge와 같은 식. 그 구 주간 지수가 없으면 단계를 만들 수 없다
    if row.get("last_price") is not None and row.get("last_price_adjusted") is not None:
        cx = prof["complex"]
        gu, index = cx.get("index_region") or cx["gu"], math.expm1(row["index_change"]) * 100
        d = date.fromisoformat(str(fair["base_date"])) - timedelta(days=int(row["last_days"]))
        moved, adjusted = change_text(gu, index, (row["fair_price"] / row["last_price_adjusted"] - 1) * 100)
        # "기준으로 삼은": 신고 기한(30일)이 지난 마지막 거래. 더 최근 거래는 아래 "최근 거래를 반영해"에 들어간다 (보정 B)
        text = f"기준으로 삼은 거래는 {d.year}년 {d.month}월 {d.day}일 {int(row['last_floor'])}층, {won(row['last_price'])}입니다. "
        text += f"{moved}. {adjusted}. 그래서 예상 거래가는 {price}입니다."
        label = "구 집값 변화" if region(cx) == "seoul" else "지역 집값 변화"
        chips.append({"label": label, "value": f"{_r1(index)}%", "target": "flow"})
    else:
        text = f"예상 거래가는 {price}입니다. 계산 과정을 나눠 보여 드릴 자료가 없습니다."
    text += f" 비슷한 집 10건 중 8건은 {won(row['range_low'])}에서 {won(row['range_high'])} 사이에 거래됐습니다."
    if compare := compare_sentence(a, prof, fair):
        text += " " + compare
    if asking is not None:
        j = a.judge(cid, fair["area_m2"], row["floor"], asking)
        text += " " + asking_sentence(asking, j["judgment"], j["diff_pct"])
    chips.append({"label": "비교해 볼 만한 단지", "value": f"{len(prof['similar']['same_gu'][:3])}곳", "target": "similar"})
    return {"text": base + text, "chips": chips, **meta}


def space_sentence(area: int) -> str:
    """'작다 · 좁다'는 근거가 없어 쓰지 않고 정부 기준과 견준 사실만 (사용자 결정 2026-12-16). 평형은 반올림 값이라 같으면 '비슷'."""
    head = f"전용 {area}㎡는 정부 최저주거기준에서 "
    for i, (who, limit) in enumerate(MIN_SPACE):
        if area > limit:
            continue
        if area == limit:
            return f"{head}{who}에게 필요한 최소 면적({limit}㎡)과 비슷합니다"
        if i == 0:
            return f"{head}{who}에게 필요한 최소 면적({limit}㎡)에 못 미칩니다"
        prev, below = MIN_SPACE[i - 1]
        return f"{head}{prev}에게 필요한 최소 면적({below}㎡)은 넘고, {who}의 최소 면적({limit}㎡)에는 못 미칩니다"
    last, limit = MIN_SPACE[-1]
    return f"{head}{last}에게 필요한 최소 면적({limit}㎡)을 넘습니다"


def _facts_as_tags(c: dict, base_date) -> list[str]:
    """규칙 태그가 없는 경기 · 인천: 준공연도와 재건축 단계만으로 말할 수 있는 것. 연수는 apt-core tags와 같다.
    재건축 연한은 시도 조례가 20 ~ 30년에서 정하므로(도시정비법 시행령 2조) 어느 시도든 지난 30년만 쓴다."""
    age = int(str(base_date)[:4]) - c["built_year"] if c.get("built_year") else None
    kind = "" if age is None else "신축" if age <= 5 else "준신축" if age <= 10 else "재건축 연한 도달" if age >= 30 else ""
    return [kind, "재건축 추진 중" if c.get("rebuild_stage") else ""]


def newlywed(a: Analysis, cid: str, area: float, floor: int | None) -> Evidence:
    """맞는 점 · 확인할 점은 서버가 규칙으로 나누고 AI는 글만 쓴다 (ai-design 4-3). 멀다고 단점이라 하지 않고 거리만 준다."""
    prof, fair = a.apartment(cid), a.fair_price(cid, area)
    row = _pick_floor(fair, floor)
    c = prof["complex"]
    tags = [t.strip() for t in (c.get("tags") or "").split("·")] if c.get("tags") else _facts_as_tags(c, fair["base_date"])
    good, check, distance, unknown = [], [], [], []
    school = c.get("assigned_school")
    for name, m, limit, missing in (
        ("역 출입구", c.get("station_exit_m"), STATION_NEAR_M, "역 출입구까지 거리"),
        (f"아이가 생기면 배정되는 {school}", c.get("assigned_school_m"), SCHOOL_NEAR_M, f"배정되는 {school}까지 거리" if school else "배정 초등학교"),
    ):
        if m is None:
            unknown.append(missing)
        elif m <= limit:
            good.append(f"{name}가 {round(m)}m로 가깝습니다")
        else:
            distance.append(f"{name}까지 {round(m):,}m")
    year, households = c.get("built_year"), c.get("households")
    for tag in ("신축", "준신축"):
        if tag in tags and year:
            good.append(f"{year}년에 지은 {tag} 단지입니다")
    stage = c.get("rebuild_stage")
    if stage in ("이주", "착공"):  # 비웠거나 헐고 있는 집: 집 안 상태를 보라는 말이 맞지 않는다
        check.append(f"재건축 {stage} 단계인 단지라 지금 들어가 살 수 있는지부터 확인하는 것이 좋습니다")
        tags = []
    if "재건축 연한 도달" in tags and year:
        check.append(f"{year}년에 지어 재건축 연한이 된 단지라 집 안 상태를 직접 확인하는 것이 좋습니다")
    if "재건축 추진 중" in tags:
        check.append("재건축이 추진 중이라 지금 어느 단계인지 확인하는 것이 좋습니다")
    if households and households < MANAGED_MIN:
        check.append(
            f"{households}세대로, 관리사무소 같은 전문 관리를 의무로 두는 규모({MANAGED_MIN}세대 이상)가 아니라서 관리를 어떻게 하는지 확인하는 것이 좋습니다"
        )
    facts = {
        "complex": {k: c[k] for k in ("name", "gu", "dong")},
        "good": good,
        "check": check,
        "distance": distance,
        "space": space_sentence(fair["area_m2"]),
        "unknown": unknown + UNKNOWN,
    }
    chips = [
        {"label": "배정 초등학교", "value": c.get("assigned_school") or "자료 없음", "target": "school"},
        {"label": "평형", "value": f"전용 {fair['area_m2']}㎡", "target": "fair"},
    ]
    meta = dict(version=fair["version"], base_date=str(fair["base_date"]), floor=row["floor"], pyeong=fair["area_m2"], area=region(c))
    return Evidence("newlywed", facts, chips, **meta)


def newlywed_text(f: dict) -> str:
    """AI 없이 쓴 답: AI는 근거에 없는 장점("출퇴근 동선이 가깝다")을 덧붙였다 (ai-design 4-3, 2026-12-16)."""
    good, check = (" ".join(x + "." for x in f[k]) for k in ("good", "check"))
    parts = [f"신혼부부라면 이런 점이 맞습니다. {good}" if good else "지금 있는 자료에서는 신혼부부에게 맞는 점으로 꼽을 것이 없습니다."]
    if check:
        parts.append(f"계약 전에 확인해 보세요. {check}")
    parts.append(f["space"] + "." + (f" 거리는 {', '.join(f['distance'])}입니다." if f["distance"] else ""))
    parts.append(f"{', '.join(f['unknown'])}는 자료가 없습니다.")
    return "\n\n".join(parts)
