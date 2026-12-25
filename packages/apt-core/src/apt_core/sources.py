"""원본 파일 → merge 입력 표 (모듈별 T1 테스트가 쓰는 읽기 · 준비 그대로 한곳에).

- read(root): 원본 읽기 (파싱까지). build(raw, months): 입력 표 만들기. load = build(read(root))
- 둘을 나눈 이유: 그날 공표돼 있던 원본만 남겨 다시 만드는 시점 검사(test_merge)가 그 사이에서 원본을 자른다
- 공시가격 호 단위 원본(gitignore)이 없으면 커밋된 중간 표(필지 × 연도 · 필지 × 연도 × 면적대 · 단지 면적 구성)를 읽는다 (CI).
  원본이 있으면 원본으로 계산하고, 그 값이 중간 표와 같은지는 test_complex가 확인한다 (원본 대조 기록 R13 "official")
- 경로는 지금 저장소 구조(data/...)다. ② 파이프라인은 같은 함수를 스냅숏 경로로 부른다 (설계 2장).
  파일 읽기만 하고 쓰기 · 네트워크 · 환경변수는 없다.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from apt_core.features import academy, base, last_trade, market, policy, rate, rent, school, supply
from apt_core.features import complex as cx
from apt_core.features import demographics as demo
from apt_core.features import location as loc
from apt_core.features import market_leading as ml


def committed_official(processed: Path) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """커밋된 공시 중간 표 → (price_lot, price_band, mix). 필지 표는 거래마다 지번이 달라 단지 대표 필지만으로는 모자라 전체를 둔다."""
    return (
        pd.read_parquet(processed / "official_price_lot_v2.parquet"),
        pd.read_parquet(processed / "official_price_band_v2.parquet"),
        pd.read_parquet(processed / "complex_unit_mix_v2.parquet"),
    )


def read(root: Path, official_raw: bool | None = None) -> dict:
    """official_raw: None = 원본이 있으면 원본, 없으면 커밋된 중간 표. True인데 원본이 없으면 실패."""
    processed, external = root / "data" / "v2_5year_seoul" / "processed", root / "data" / "external"
    official = sorted((external / "official_price").glob("apt_official_price_seoul_*.parquet"))
    if official_raw is None:
        official_raw = bool(official)
    if official_raw and not official:
        raise FileNotFoundError("공시가격 호 단위 원본 없음 (data/external/official_price, gitignore)")
    edss = processed / "edss"
    xl = lambda name: pd.read_excel(external / name, sheet_name=0, header=None)  # noqa: E731
    return {
        "trades": pd.read_parquet(processed / "apt_trade_raw.parquet"),
        "warmup": pd.read_parquet(processed / "apt_trade_warmup_raw.parquet"),
        "rent": pd.read_parquet(processed / "apt_rent_raw.parquet"),
        "geocode": pd.read_csv(external / "geocode_cache.csv", encoding="utf-8-sig"),
        "weekly_index": pd.read_csv(external / "rone_weekly" / "apt_sale_index_weekly_gu.csv", dtype={"주": str}),
        "base_rate": pd.read_csv(external / "한국은행_기준금리.csv"),
        "loan_rate": pd.read_csv(external / "mortgage_rent_loan_rate_monthly.csv"),
        "official_units": pd.concat([cx.official_units(pd.read_parquet(p)) for p in official], ignore_index=True) if official_raw else None,
        "official_tables": None if official_raw else committed_official(processed),
        "building_title": pd.read_parquet(external / "building_register_apt_seoul_20261022.parquet"),
        "building_recap": pd.read_parquet(external / "building_register_recap_seoul_20261022.parquet"),
        "jeongbi": cx.read_jeongbi(external / "jeongbi" / "seoul_jeongbi_status_202606.xlsx"),
        "school": (
            pd.read_parquet(processed / "school" / "edss_school_environment_2021_2025.parquet"),
            pd.read_parquet(edss / "student_movement_2021_2025.parquet"),
            pd.read_parquet(edss / "school_overview_2021_2025.parquet"),
            pd.read_parquet(edss / "building_status_2021_2025.parquet"),
        ),
        "store_edu": pd.read_parquet(processed / "academy" / "store_education_2020_2026.parquet"),
        "events": policy.read_events(external / "housing_policy_events_v2.csv"),
        "zone_gu": policy.read_zones(external / "policy_zone_status_by_gu_v2.csv"),
        "zone_dong": policy.read_zones(external / "policy_zone_status_by_dong_v2.csv"),
        "seongsu_geojson": json.loads((external / "jeongbi" / "seongsu_strategic_zone.geojson").read_text(encoding="utf-8")),
        "permit_rules": pd.read_csv(external / "policy_permit_complex_rules.csv", encoding="utf-8-sig"),
        "kosis": {p.stem: pd.read_parquet(p) for p in sorted((external / "kosis").glob("*.parquet"))},
        "supply_official": pd.read_csv(external / "supply_official" / "molit_seoul_permit_completion.csv", encoding="utf-8-sig"),
        "unsold": pd.read_parquet(processed / "supply" / "unsold_seoul_gu_monthly.parquet"),
        "announcements": pd.read_parquet(max((external / "applyhome").glob("apt_announcements_seoul_*.parquet"))),  # 최근 스냅숏 (② 수집이 날짜 이름)
        "market_leading": {
            "sale_supply": ml.clean_supply(ml.read_rone_csv(external / "(월) 매매수급동향_아파트.csv"), "매매수급지수"),
            "jeonse_supply": ml.clean_supply(ml.read_rone_csv(external / "(월) 전세수급동향_아파트.csv"), "전세수급지수"),
            "sale_price": ml.clean_price(ml.read_rone_csv(external / "(월) 매매가격지수_주택종합.csv"), "매매"),
            "jeonse_price": ml.clean_price(ml.read_rone_csv(external / "(월) 전세가격지수_주택종합.csv"), "전세"),
            "housing_csi": ml.clean_bok(xl("주택가격전망CSI와 미분양주택.xlsx"), "주택가격전망CSI"),
            "ccsi": ml.clean_bok(xl("소비자심리지수(CCSI).xlsx"), "CCSI"),
        },
        "stations": pd.read_excel(external / "subway_stations.xlsx"),
        "entrances": pd.read_csv(external / "subway_entrances.csv", dtype={"지하철역ID": str, "출입구번호": str}),
        "station_ids": pd.read_csv(external / "subway_station_ids_v2.csv", dtype=str)["지하철역ID"],
        "stores": pd.read_csv(external / "large_scale_store.csv", encoding="cp949", low_memory=False, dtype={"관리번호": str}),
        "store_coords": pd.read_csv(external / "large_store_coords.csv", dtype={"관리번호": str}),
        "workplace": pd.read_csv(external / "workplace_population.csv", encoding="cp949", dtype={"행정동_코드": str, "기준_년분기_코드": str}),
        "admin_area": pd.read_csv(external / "서울시 상권분석서비스(영역-행정동).csv", encoding="cp949", dtype={"행정동_코드": str}),
    }


def build(raw: dict, months: pd.PeriodIndex) -> dict:
    """months: 구 × 월 표를 만들 기준월 (질의 행의 기준월을 모두 덮어야 한다)."""
    until = months.max().to_timestamp()
    s: dict = {"geocode": raw["geocode"], "weekly_index": raw["weekly_index"]}

    hist = base.clean(raw["trades"])
    b = base.compute(hist, s["geocode"])
    hist["거래유형"], hist["위도"], hist["경도"] = b["거래유형"], b["위도"], b["경도"]
    hist["평당가"] = hist["거래금액"].astype(float) / (hist["전용면적"].astype(float) / 3.3058)
    s["history"] = hist

    # 직전 거래 · 시장 · 금리
    s["last_trade_ref"] = last_trade.build_reference(pd.concat([raw["warmup"], raw["trades"]], ignore_index=True))
    pool = market.trade_pool(base.clean(raw["trades"]), raw["warmup"])
    s["market"] = market.compute(pool, until=until)
    s["rate"] = rate.compute(rate.monthly_rates(raw["base_rate"], raw["loan_rate"]), until=until)

    # 단지
    complexes = cx.complexes_of(hist)
    if raw["official_units"] is not None:
        s["price_lot"], s["price_band"] = cx.official_tables(raw["official_units"])
        s["mix"] = cx.unit_mix(raw["official_units"], complexes)
    else:
        s["price_lot"], s["price_band"], mix = raw["official_tables"]
        if (new := ~complexes["단지일련번호"].isin(mix["단지일련번호"])).any():  # 결측으로 조용히 넘어가지 않게
            raise ValueError(f"커밋된 면적 구성에 없는 단지 {int(new.sum())}곳 — 공시가격 원본으로 다시 계산 필요")
        s["mix"] = complexes[["단지일련번호"]].merge(mix, on="단지일련번호", how="left", validate="one_to_one")
    s["attrs"] = cx.attributes(complexes, raw["building_title"], raw["building_recap"])
    s["title"] = raw["building_title"][["sigunguCd", "bjdongCd", "bun", "ji", "bldNm", "dongNm", "hhldCnt", "useAprDay"]]  # 화면 세대수용 (pipeline facts)
    s["zone_of"] = cx.rebuild_zones(raw["jeongbi"], complexes)

    # 학교 · 학원
    s["schools"] = school.school_table(*raw["school"])
    s["store_edu"] = raw["store_edu"]
    s["academy_clusters"] = academy.clusters(s["store_edu"])

    # 정책
    s["events"], s["zone_gu"] = raw["events"], raw["zone_gu"]
    xy = hist.assign(법정동=hist["법정동"].astype(str).str.strip()).drop_duplicates("단지일련번호")[["단지일련번호", "단지명", "법정동", "위도", "경도"]]
    s["apt_dong"] = policy.permit_rules(raw["permit_rules"], policy.apartment_permit_zones(raw["zone_dong"]), xy, raw["seongsu_geojson"])
    all_gu = sorted(base.SEOUL_GU.values())
    grid = pd.DataFrame([(str(m), g) for m in months for g in all_gu], columns=["기준월", "자치구"])
    s["policy_region"] = policy.region_month(s["events"], grid, s["zone_gu"], policy.reference_trades(hist))

    # 인구 · 재고 · 공급
    kosis = raw["kosis"]
    s["demographics"] = demo.compute(demo.base_table(kosis), months).assign(기준월=lambda d: d["month"].astype(str))
    stock = demo.housing_stock(kosis["DT_1JU1501"], all_gu, months).assign(기준월=lambda d: d["month"].astype(str))
    s["supply"] = supply.compute(
        grid, supply.official_monthly(raw["supply_official"]), raw["unsold"], supply.prepare_announcements(raw["announcements"], all_gu), stock
    )

    # 시장 선행 · 전월세
    s["market_leading"] = ml.compute(ml.base_table(**raw["market_leading"]), until=months.max()).assign(기준월=lambda d: d["기준월"].astype(str))
    r, j = rent.clean(raw["rent"])
    s["rent"] = rent.tables(r, j, pool[["법정동시군구코드", "법정동", "거래월일자", "평당가"]], until=until)

    # 위치
    st = loc.stations(raw["stations"])
    s["location"] = (
        st,
        loc.entry_points(raw["entrances"], st, raw["station_ids"]),
        loc.stores(raw["stores"], raw["store_coords"]),
        loc.job_quarters(raw["workplace"], raw["admin_area"]),
    )
    return s


def load(root: Path, months: pd.PeriodIndex) -> dict:
    return build(read(root), months)
