"""공급면적: 건축물대장 전유공용면적에서 지번 × 평형마다 대표 한 집을 받는다 (web-design 7-2, 2026-12-16). 잘 바뀌지 않는 값이라 새 평형만 더 받는다.

    uv run python -m jegap_pipeline.collect.register_area            # 하루 한도에 걸리면 멈춘다. 다음 날 다시 돌리면 이어 받는다

- 받은 원본은 work/register_area/units.jsonl, 계산한 표는 data/external/supply_area_seoul.csv
- 대표 집은 공시가격 호 단위 원본(개발 PC에만 있음)에서 고른다
- 공급 = 전용 + 주건축물 공용 가운데 벽체 · 계단 · 복도 · 승강기 · 홀. 지하는 옛 아파트의 대피소 · 지하실만 (그때 공급면적에 들어갔다)
"""

from __future__ import annotations

import json
import re
import sys
import time

import pandas as pd
import requests
from apt_core.features import complex as cx

from jegap_pipeline.collect import EXT, PROC, ROOT, WORK, key, mask

URL = "https://apis.data.go.kr/1613000/BldRgstHubService/getBrExposPubuseAreaInfo"
RAW = ROOT / "work" / "register_area" / "units.jsonl"
OUT = ROOT / EXT / "supply_area_seoul.csv"
HOMES = re.compile(r"벽체|계단|복도|승강|엘리|엘레|ELE|EV|E/V|홀|통로|로비|현관|코아|코어", re.I)
SHELTER = re.compile(r"대피|지하실|피난")
UNDER = re.compile(r"^지(?!상)")
FIELDS = ("dongNm", "hoNm", "flrNoNm", "exposPubuseGbCdNm", "mainAtchGbCdNm", "etcPurps", "area")
# 공시가격과 대장의 동 · 호 표기가 달라 ('101' · '101동' · '1001호') 차례로 묻는다
FORMS = [("{d}", "{h}"), ("{d}동", "{h}"), ("{d}", "{h}호"), ("{d}동", "{h}호"), (None, "{h}"), (None, "{h}호")]


class DailyLimit(RuntimeError):
    pass


def _shared(rows: list[dict], area: float) -> list[dict]:
    """응답 줄들에서 전용면적이 area인 한 집을 골라, 공급면적에 들어가는 공용 줄. 그런 집이 없으면 빈 목록."""
    homes: dict[tuple, list[dict]] = {}
    for r in rows:
        homes.setdefault((r["dongNm"], r["hoNm"]), []).append(r)
    for home in homes.values():
        own = [float(r["area"]) for r in home if r["exposPubuseGbCdNm"] == "전유"]
        if not own or abs(sum(own) - area) > 0.02:
            continue
        return [
            r
            for r in home
            if r["exposPubuseGbCdNm"] == "공용"
            and r["mainAtchGbCdNm"] == "주건축물"
            and (SHELTER if UNDER.match(r["flrNoNm"].strip()) or "지하실" in r["etcPurps"] else HOMES).search(r["etcPurps"])
        ]
    return []


def supply_m2(rows: list[dict], area: float) -> float | None:
    """전용면적이 area인 집의 공급면적. 그런 집이 없거나 더할 공용 줄이 없으면 None."""
    shared = _shared(rows, area)
    return round(area + sum(float(r["area"]) for r in shared), 2) if shared else None


def has_wall(rows: list[dict], area: float) -> bool:
    """공용에 벽체가 따로 적혀 있나. 없으면 외벽이 빠져 공급면적이 작게 나오는 단지가 많다."""
    return any("벽체" in r["etcPurps"] for r in _shared(rows, area))


def floor_ratio(title: pd.DataFrame, price: pd.DataFrame) -> pd.Series:
    """지번마다 건물 연면적(용적률 산정용) ÷ 모든 집 전용면적 합 — 공급 ÷ 전용과 맞대 볼 값."""
    t = title[(title["mainAtchGbCdNm"] == "주건축물") & (title["platGbCd"].astype(str) == "0")].drop_duplicates("mgmBldrgstPk")
    lot = t["sigunguCd"].astype(str) + t["bjdongCd"].astype(str).str.zfill(5) + t["bun"].astype(str).str.zfill(4) + t["ji"].astype(str).str.zfill(4)
    floor = pd.to_numeric(t["vlRatEstmTotArea"], errors="coerce").groupby(lot).sum()
    return (floor[floor > 0] / price.groupby("lot")["area_m2"].sum()).dropna()


def homes() -> pd.DataFrame:
    """공시가격 호 단위 원본 — 지번 · 동 · 호 · 전용면적."""
    price = sorted((ROOT / EXT / "official_price").glob("apt_official_price_seoul_*.parquet"))[-1]
    o = pd.read_parquet(price, columns=["법정동코드", "본번", "부번", "동명", "호명", "전용면적"])
    z = lambda c, w: o[c].astype(str).str.zfill(w)  # noqa: E731
    o["lot"], o["area_m2"] = z("법정동코드", 10) + z("본번", 4) + z("부번", 4), pd.to_numeric(o["전용면적"], errors="coerce").round(2)
    return o


def targets() -> pd.DataFrame:
    """5년간 거래된 지번 × 평형 — 대표 전용면적(가장 많이 거래된 면적)과 그 면적의 한 집. 거래 많은 순."""
    snap = sorted(p for p in WORK.iterdir() if (p / PROC / "apt_trade_raw.parquet").exists())[-1]
    cols = ["법정동시군구코드", "법정동읍면동코드", "법정동본번코드", "법정동부번코드", "전용면적"]
    t = pd.read_parquet(snap / PROC / "apt_trade_raw.parquet", columns=cols)
    t = pd.DataFrame({"lot": cx.lot_of(t), "area_m2": t["전용면적"].astype(float).round(2)})
    t["pyeong"] = t["area_m2"].round().astype(int)
    n = t.groupby(["lot", "pyeong", "area_m2"]).size().rename("n").reset_index()
    rep = n.sort_values("n", ascending=False, kind="stable").drop_duplicates(["lot", "pyeong"])
    o = homes()
    o["pyeong"] = o["area_m2"].round()
    units = o.groupby(["lot", "pyeong"]).size().rename("units").reset_index()
    home = o.drop_duplicates(["lot", "area_m2"])[["lot", "area_m2", "동명", "호명"]]
    return rep.merge(home, on=["lot", "area_m2"]).merge(units, on=["lot", "pyeong"])


def ask(params: dict) -> list[dict]:
    for i in range(6):
        time.sleep(0.15 if i == 0 else min(2**i, 30))
        try:
            r = requests.get(URL, {"serviceKey": key("DATA_GO_KR_API_KEY"), "_type": "json", "numOfRows": 100, "pageNo": 1, **params}, timeout=60)
            if "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS" in r.text:
                raise DailyLimit
            items = r.json()["response"]["body"].get("items") or {}
        except (requests.RequestException, ValueError, KeyError) as e:
            last = mask(str(e))
            continue
        items = items.get("item", []) if isinstance(items, dict) else []
        return [{k: x[k] for k in FIELDS} for x in (items if isinstance(items, list) else [items])]
    raise RuntimeError(f"응답 실패: {last}")


def collect(todo: pd.DataFrame) -> None:
    RAW.parent.mkdir(parents=True, exist_ok=True)
    done = {(x["lot"], x["pyeong"]) for x in map(json.loads, RAW.open(encoding="utf-8"))} if RAW.exists() else set()
    worked: dict[str, int] = {}  # 지번마다 통한 표기 → 다음 평형은 한 번에
    with RAW.open("a", encoding="utf-8") as f:
        for i, x in enumerate(todo.itertuples(), 1):
            if (x.lot, x.pyeong) in done:
                continue
            base = {"sigunguCd": x.lot[:5], "bjdongCd": x.lot[5:10], "bun": x.lot[10:14], "ji": x.lot[14:]}
            rows: list[dict] = []
            for n in sorted(range(len(FORMS)), key=lambda n: n != worked.get(x.lot, 0)):
                d, h = FORMS[n]
                rows = ask(base | {"hoNm": h.format(h=x.호명)} | ({"dongNm": d.format(d=x.동명)} if d else {}))
                if rows:
                    worked[x.lot] = n
                    break
            f.write(json.dumps({"lot": x.lot, "pyeong": int(x.pyeong), "area_m2": x.area_m2, "units": int(x.units), "rows": rows}, ensure_ascii=False) + "\n")
            f.flush()
            if i % 500 == 0:
                print(f"  {i:,}/{len(todo):,}", flush=True)


def table() -> pd.DataFrame:
    raw = [json.loads(line) for line in RAW.open(encoding="utf-8")]
    t = pd.DataFrame(
        [
            {
                **{k: x[k] for k in ("lot", "pyeong", "area_m2", "units")},
                "supply_m2": supply_m2(x["rows"], x["area_m2"]),
                "wall": has_wall(x["rows"], x["area_m2"]),
            }
            for x in raw
        ]
    )
    title = sorted((ROOT / EXT).glob("building_register_apt_seoul_*.parquet"))[-1]
    t["floor_ratio"] = t["lot"].map(floor_ratio(pd.read_parquet(title), homes())).round(4)
    return t.sort_values(["lot", "pyeong"])[["lot", "pyeong", "area_m2", "supply_m2", "units", "wall", "floor_ratio"]]


def main() -> None:
    todo, limit = targets(), False
    try:
        collect(todo)
    except DailyLimit:
        limit = True
    t = table()
    t.to_csv(OUT, index=False)
    print(f"{len(t):,}/{len(todo):,} 평형, 공급면적 있음 {t['supply_m2'].notna().mean():.1%}" + (" — 하루 한도, 내일 이어서" if limit else ""))
    sys.exit(3 if limit else 0)


if __name__ == "__main__":
    main()
