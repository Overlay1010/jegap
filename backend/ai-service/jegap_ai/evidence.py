"""근거 묶음 (ai-design 4-2 · 4-3): 분석 API 응답에서 Claude에 넘길 사실 JSON과 근거 칩을 만든다. 계산은 표기 바꾸기 · 반올림만.

정한 것 (설계 12장 빌더 몫): 층을 안 주면 그 평형 층 목록의 가운데, 비교 단지 = 같은 구 유사 단지 앞 3곳,
각 단지 값 = 기본 평형의 3.3㎡당 예상 거래가(지도와 같은 값) · 준공 · 세대수 · 역 출입구 · 배정 초등학교 · 재건축 단계.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from .analysis import Analysis, Unavailable

UNKNOWN = ["대규모 점포까지 거리", "학원 수", "유치원", "어린이집", "소아과"]  # 1차는 서빙 표에 없음 (ai-design 4-3)
# 신혼부부 대출 · 청약은 링크로만 (ai-design 2장). 2026-12-14 확인: 두 주소 모두 200 (주택도시기금은 브라우저 User-Agent 필요)
LINKS = [{"name": "주택도시기금", "url": "https://nhuf.molit.go.kr/"}, {"name": "청약홈", "url": "https://www.applyhome.co.kr/"}]
RANGE_MEANING = "비슷한 집 10건 중 8건이 이 가격대 안에서 거래됐어요"


@dataclass
class Evidence:
    question: str
    facts: dict
    chips: list[dict]
    stage: str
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


def _similar(a: Analysis, prof: dict) -> list[dict]:
    out = []
    for s in prof["similar"]["same_gu"][:3]:
        p = a.profile(s["complex_id"])
        c = p["complex"]
        item = {
            "name": c["name"],
            "built_year": c["built_year"],
            "households": c["households"],
            "station_exit_m": round(c["station_exit_m"]) if c.get("station_exit_m") is not None else None,
            "assigned_school": c.get("assigned_school") or None,
            "rebuild_stage": c.get("rebuild_stage") or "없음",
        }
        if p.get("default_area") is not None:
            f = a.fair_price(s["complex_id"], p["default_area"])
            item["area_m2"] = f["area_m2"]
            item["value_per_3_3m2"] = f["value"]
            item["value_per_3_3m2_text"] = won(f["value"])
        out.append(item)
    return out


def _base(prof: dict, fair: dict) -> dict:
    c = prof["complex"]
    return {
        "complex": {"name": c["name"], "gu": c["gu"], "dong": c["dong"], "built_year": c["built_year"], "households": c["households"]},
        "area_m2": fair["area_m2"],
        "base_date": str(fair["base_date"]),
    }


def why_price(a: Analysis, cid: str, area: float, floor: int | None, asking: int | None) -> Evidence:
    prof, fair = a.profile(cid), a.fair_price(cid, area)
    row = _pick_floor(fair, floor)
    facts = {**_base(prof, fair), "floor": row["floor"]}
    meta = dict(version=fair["version"], base_date=str(fair["base_date"]), floor=row["floor"], pyeong=fair["area_m2"])
    if not row["judgeable"]:  # 참고용: 이유 문장만, 가격 숫자 없음 (ai-design 4-2)
        facts["reference_reason"] = row["reference_reason"]
        chips = [{"label": "비교하기 어려운 이유", "value": row["reference_reason"], "target": "fair"}]
        return Evidence("why_price", facts, chips, "none", **meta)

    stage, judged = "none", None
    if asking is not None:
        judged = a.judge(cid, fair["area_m2"], row["floor"], asking)
        stage = judged["judgment"]
        facts["asking"] = {"asking_price": asking, "asking_price_text": won(asking), "judgment": stage, "diff_pct": _r1(judged["diff_pct"])}

    tr = a.trades(cid, area, 5)
    facts["fair_price"], facts["fair_price_text"] = row["fair_price"], won(row["fair_price"])
    facts["range"] = {"low": row["range_low"], "high": row["range_high"], "low_text": won(row["range_low"]), "high_text": won(row["range_high"])}
    facts["range"]["meaning"] = RANGE_MEANING
    # 설명 4단계 (v4-design 6-3): 호가 비교 응답이 있으면 그 explain, 없으면 같은 행에서 같은 식으로 (분석 API judge와 같은 계산)
    ex = (judged or {}).get("explain")
    if ex is None and row.get("last_price") is not None and row.get("last_price_adjusted") is not None:
        ex = {
            "last_price": row["last_price"],
            "last_floor": row["last_floor"],
            "last_contract_date": str(date.fromisoformat(str(fair["base_date"])) - timedelta(days=int(row["last_days"]))),
            "index_change_pct": math.expm1(row["index_change"]) * 100,
            "adjusted_price": row["last_price_adjusted"],
            "model_adjust_pct": (row["fair_price"] / row["last_price_adjusted"] - 1) * 100,
        }
    if ex is not None:
        facts["explain"] = {
            "last_price": int(ex["last_price"]),
            "last_price_text": won(ex["last_price"]),
            "last_contract_date": str(ex["last_contract_date"]),
            "last_floor": int(ex["last_floor"]),
            "index_change_pct": _r1(ex["index_change_pct"]),
            "adjusted_price": int(round(ex["adjusted_price"])),
            "adjusted_price_text": won(ex["adjusted_price"]),
            "model_adjust_pct": _r1(ex["model_adjust_pct"]),
            "fair_price": row["fair_price"],
            "fair_price_text": won(row["fair_price"]),
        }
    facts["trades"] = [
        {"contract_date": str(t["contract_date"]), "floor": t["floor"], "price": t["price"], "price_text": won(t["price"]), "not_in_model": t["not_in_model"]}
        for t in tr["trades"]
    ]
    facts["cancelled_count"] = tr["cancelled_count"]
    facts["similar"] = _similar(a, prof)

    chips = [
        {"label": "예상 거래가", "value": won(row["fair_price"]), "target": "fair"},
        {"label": "같은 평형 최근 거래", "value": f"{len(facts['trades'])}건", "target": "trades"},
    ]
    if "explain" in facts:
        chips.append({"label": "구 집값 변화", "value": f"{facts['explain']['index_change_pct']}%", "target": "flow"})
    chips.append({"label": "비교해 볼 만한 단지", "value": f"{len(facts['similar'])}곳", "target": "similar"})
    return Evidence("why_price", facts, chips, stage, **meta)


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
    return Evidence("newlywed", facts, chips, "none", **meta)
