"""수집 실행: 수집 폴더 준비(seed) → 출처별 수집. 같은 --day로 다시 돌리면 끝난 단계 · 받은 (구, 월)은 건너뛴다 (이어 받기).

uv run python -m jegap_pipeline.collect --day 2026-12-04
uv run python -m jegap_pipeline.collect --day 2026-12-04 --only trade geocode
uv run python -m jegap_pipeline.collect --day 2026-12-04 --redo rone     # 끝난 단계 다시
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

from jegap_pipeline.collect import EXT, PROC, ROOT, WORK, capital_inputs, capital_weekly, molit, officetel, places, stats, supply

# apt_core.sources.read가 읽는 파일 (공시가격 호 단위 원본 제외 — 커밋된 중간 표를 쓴다). 수집 단계가 바꾸지 않는 것은 저장소 값 그대로
SEED = [
    *[PROC / f for f in ["apt_trade_raw.parquet", "apt_trade_warmup_raw.parquet", "apt_rent_raw.parquet", "official_price_lot_v2.parquet",
                         "official_price_band_v2.parquet", "complex_unit_mix_v2.parquet", "school/edss_school_environment_2021_2025.parquet",
                         "edss/student_movement_2021_2025.parquet", "edss/school_overview_2021_2025.parquet", "edss/building_status_2021_2025.parquet",
                         "academy/store_education_2020_2026.parquet", "supply/unsold_seoul_gu_monthly.parquet"]],
    *[EXT / f for f in ["geocode_cache.csv", "rone_weekly/apt_sale_index_weekly_gu.csv", "rone_weekly/apt_jeonse_index_weekly_gu.csv",
                        "rone_weekly/apt_supply_demand_weekly_seoul.csv", "한국은행_기준금리.csv", "mortgage_rent_loan_rate_monthly.csv",
                        "building_register_apt_seoul_20261022.parquet", "building_register_recap_seoul_20261022.parquet",
                        "jeongbi/seoul_jeongbi_status_202606.xlsx", "jeongbi/seongsu_strategic_zone.geojson",
                        "supply_official/molit_seoul_permit_completion.csv", "(월) 매매수급동향_아파트.csv", "(월) 전세수급동향_아파트.csv",
                        "(월) 매매가격지수_주택종합.csv", "(월) 전세가격지수_주택종합.csv", "주택가격전망CSI와 미분양주택.xlsx", "소비자심리지수(CCSI).xlsx",
                        "subway_stations.xlsx", "subway_entrances.csv", "subway_station_ids_v2.csv", "large_scale_store.csv", "large_store_coords.csv",
                        "workplace_population.csv", "서울시 상권분석서비스(영역-행정동).csv"]],
]  # fmt: skip
# 손으로 관리하는 표 (정책 이벤트 · 구역) — 저장소에서 고친 값이 바로 들어가게 매번 다시 복사
MANUAL = [
    EXT / f
    for f in [
        "housing_policy_events_v2.csv",
        "policy_zone_status_by_gu_v2.csv",
        "policy_zone_status_by_dong_v2.csv",
        "policy_permit_complex_rules.csv",
        "supply_area_seoul.csv",
    ]
] + [capital_weekly.TABLES / "permit_zones.csv"]
GLOBS = [
    officetel.DATA / "processed" / "officetel_base_price_seoul_*.parquet",
    officetel.DATA / "processed" / "officetel_*_raw.parquet",
    officetel.DATA / "processed" / "officetel_trade_2016_2020.parquet",  # 다시 받지 않는 옛 거래
    officetel.DATA / "raw" / "geocode.csv",
    EXT / "kosis" / "*.parquet",
    EXT / "applyhome" / "apt_announcements_seoul_*.parquet",
    EXT / "kapt" / "kapt_*_seoul_*.parquet",
    capital_weekly.TABLES / "*.parquet",  # 경기 · 인천의 거의 안 바뀌는 재료
]


def seed(snap: Path) -> None:
    files = SEED + [p.relative_to(ROOT) for g in GLOBS for p in sorted(ROOT.glob(g.as_posix()))]
    for rel in files + MANUAL:
        dst = snap / rel
        if dst.exists() and rel not in MANUAL:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", required=True, help="판 기준일 (수집 폴더 이름)")
    ap.add_argument("--kind", choices=["apartment", "officetel", "capital", "capital_officetel"], default="apartment")
    ap.add_argument("--only", nargs="*", help="이 단계만")
    ap.add_argument("--redo", nargs="*", default=[], help="끝난 단계도 다시")
    a = ap.parse_args()
    day = pd.Timestamp(a.day)
    end = day.to_period("M")
    snap = WORK / day.strftime("%Y-%m-%d")
    seed(snap)
    steps = {
        "trade": lambda: _molit(snap, "trade", end),
        "rent": lambda: _molit(snap, "rent", end),
        "geocode": lambda: places.geocode(snap),
        "official_price": lambda: places.unit_mix(snap),
        "weekly": lambda: stats.weekly(snap),
        "rone": lambda: stats.rone(snap),
        "ecos": lambda: stats.ecos(snap, end),
        "kosis": lambda: stats.demographics(snap, end),
        "unsold": lambda: supply.unsold(snap, end),
        "official": lambda: supply.official(snap, end),
        "applyhome": lambda: supply.applyhome(snap),
        "stores": lambda: places.stores(snap),
        "workplace": lambda: places.workplace(snap),
    }
    if a.kind == "officetel":
        steps = {
            "officetel_trade": lambda: officetel.collect(snap, "trade", end),
            "officetel_rent": lambda: officetel.collect(snap, "rent", end),
            "officetel_geocode": lambda: officetel.geocode(snap),
        }
    if a.kind == "capital":  # 금리 · 심리 · 직장인구 · 서울 학원은 apartment 수집이 받은 것을 함께 쓴다
        steps = {
            "capital_trade": lambda: capital_weekly.deals(snap, "apt_trade", end),
            "capital_complex": lambda: capital_weekly.complexes(snap),
            "capital_rent": lambda: capital_weekly.deals(snap, "apt_rent", end),
            **{f"capital_{n}": lambda n=n: _inputs(snap, n, end) for n in ("rone", "kosis", "applyhome")},
            "capital_supply": lambda: capital_weekly.supplies(snap, end),
        }
    if a.kind == "capital_officetel":
        steps = {
            "capital_offi_trade": lambda: capital_weekly.deals(snap, "offi_trade", end),
            "capital_offi_rent": lambda: capital_weekly.deals(snap, "offi_rent", end),
            "capital_offi_geocode": lambda: capital_weekly.offi_geocode(snap),
        }
    manifest_path = snap / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"day": a.day, "steps": {}}
    for name, fn in steps.items():
        if (a.only and name not in a.only) or (name in manifest["steps"] and name not in a.redo):
            continue
        t = time.time()
        print(f"[{name}]", flush=True)
        fn()
        manifest["steps"][name] = {"finished": datetime.now().isoformat(timespec="seconds"), "seconds": round(time.time() - t)}
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"수집 폴더: {snap}")


def _inputs(snap: Path, name: str, end: pd.Period) -> None:
    folder = snap / capital_weekly.RAW / name
    folder.mkdir(parents=True, exist_ok=True)
    capital_inputs.SOURCES[name](folder, end)


def _molit(snap: Path, kind: str, end: pd.Period) -> None:
    if failed := molit.collect(snap, kind, end):
        raise RuntimeError(f"{kind} 실패 {len(failed)}건 (다시 실행하면 이어 받음): {failed[:3]}")
    df = molit.assemble(snap, kind, end)
    print(f"  {kind}: {len(df):,}행", flush=True)


if __name__ == "__main__":
    main()
