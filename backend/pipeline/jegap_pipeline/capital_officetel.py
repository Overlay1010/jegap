"""경기 · 인천 오피스텔 판 만들기 (설계 v4-design 5-10). 계산 · 표 모양은 서울(jegap_pipeline.officetel)과 같고 자료와 80% 범위만 다르다.

uv run python -m jegap_pipeline.collect --day 2026-12-25 --kind capital_officetel     # 먼저 수집
uv run python -m jegap_pipeline.capital_officetel --day 2026-12-25
"""

from __future__ import annotations

import argparse
import json
from datetime import date

import pandas as pd
from apt_core import capital_officetel as co

from jegap_pipeline import officetel
from jegap_pipeline.collect import WORK, capital_weekly


def building_rows(b: pd.DataFrame, trades: pd.DataFrame) -> pd.DataFrame:
    """시군구 이름은 경기 · 인천 아파트와 같이 시도를 뺀다 (경기도 수원시 장안구 → 수원시 장안구). 비슷한 건물은 화면을 넓힐 때 채운다."""
    return officetel.building_rows(b.assign(구=b["구"].str.split(n=1).str[1]), trades)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True, help="판 기준일 = 수집 폴더 이름")
    ap.add_argument("--no-publish", action="store_true", help="서빙 표에 쓰지 않고 예상 거래가만 수집 폴더에 저장")
    ap.add_argument("--force", action="store_true", help="공개 전 검사(gates)를 건너뛴다 — 걸린 값을 사람이 확인한 뒤에만")
    a = ap.parse_args()
    day, snap, log = pd.Timestamp(a.day), WORK / a.day, officetel.timer()
    merged, tables = snap / capital_weekly.RAW / "merged", snap / capital_weekly.TABLES
    src = co.read(merged, tables)
    stations = pd.read_parquet(tables / "entrances.parquet")
    stations = stations[stations["개통일"].isna() | (stations["개통일"] <= day)]
    b, fair, n = officetel.compute(day, src, stations, co.scaled_band, log)
    if a.no_publish:
        fair.to_parquet(snap / "capital_officetel_fair_price.parquet", index=False)
        return
    collected = date.fromisoformat(json.loads((snap / "manifest.json").read_text(encoding="utf-8"))["steps"]["capital_offi_trade"]["finished"][:10])
    trades = officetel.trade_rows(co.deals(pd.read_parquet(merged / "offi_trade.parquet")), collected)
    similar = pd.DataFrame(columns=["complex_id", "scope", "rank", "similar_id", "distance"])
    officetel.publish(day, "capital_officetel", building_rows(b, src["trades"]), similar, fair, trades, n, collected, a.force, log)


if __name__ == "__main__":
    main()
