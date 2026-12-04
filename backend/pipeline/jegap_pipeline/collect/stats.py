"""통계 API: 부동산원 R-ONE 월간 · 한국은행 ECOS · KOSIS(부동산원 주간 지수 · 인구).

- R-ONE · ECOS는 지금까지 손으로 받던 파일(R-ONE CSV · ECOS CSV · 한국은행 엑셀)과 같은 배치로 쓴다 → apt-core 읽기 함수 그대로.
  R-ONE API는 지수만 준다: 원자료 = 지수 소수 둘째 자리 반올림, 전기대비증감률 = 지수(전체 자릿수) 전월 대비 % 둘째 자리 반올림
  → 손으로 받은 CSV와 서울 25개 구 2021-01 ~ 2026-07 1,675행 모두 같음 (2026-12-03 확인). 파일에는 서울 행만 쓴다 (읽기 함수가 서울만 씀).
- KOSIS는 노트북 스크립트 01b(주간 지수) · 05a(인구)를 옮긴 것 (저장 위치와 기간 끝만 인자로).
"""

from __future__ import annotations

import time
from datetime import date
from pathlib import Path

import pandas as pd

from jegap_pipeline.collect import EXT, get, key

# ── R-ONE ────────────────────────────────────────────────────────────────
RONE_URL = "https://www.reb.or.kr/r-one/openapi/SttsApiTblData.do"
RONE_START = "2021-01"  # 손으로 받은 CSV와 같은 시작 (증감률 계산에 한 달 앞 지수도 받는다)
RONE_SUPPLY = {"A_2024_00076": "(월) 매매수급동향_아파트.csv", "A_2024_00077": "(월) 전세수급동향_아파트.csv"}
RONE_PRICE = {"A_2024_00016": "(월) 매매가격지수_주택종합.csv", "A_2024_00019": "(월) 전세가격지수_주택종합.csv"}


def rone_table(statbl_id: str, start: str) -> pd.DataFrame:
    """(지역 경로, 기준월, 값) — 서울만. 지역 경로 = CLS_FULLNM ('서울>강북지역>도심권>종로구')."""
    rows, page, k = [], 1, key("RONE_API_KEY")
    params = {"KEY": k, "Type": "json", "pSize": 1000, "STATBL_ID": statbl_id, "DTACYCLE_CD": "MM", "START_WRTTIME": start.replace("-", "")}
    while True:
        body = get(RONE_URL, {**params, "pIndex": page}).json().get("SttsApiTblData")
        if not body:
            raise RuntimeError(f"R-ONE {statbl_id} 응답 없음 (키 · 표 ID 확인)")
        rows += body[1].get("row", [])
        if len(rows) >= body[0]["head"][0]["list_total_count"]:
            break
        page += 1
    d = pd.DataFrame(rows)
    if set(d["ITM_NM"]) != {"지수"}:
        raise ValueError(f"R-ONE {statbl_id} 항목이 지수만이 아님: {set(d['ITM_NM'])}")
    d = d[d["CLS_FULLNM"].fillna("").str.match(r"^서울(>|$)")]
    out = pd.DataFrame({"경로": d["CLS_FULLNM"], "기준월": pd.PeriodIndex(d["WRTTIME_IDTFR_ID"], freq="M"), "값": d["DTA_VAL"].astype(float)})
    if out.duplicated(["경로", "기준월"]).any():
        raise ValueError(f"R-ONE {statbl_id} 같은 지역 · 달이 두 번")
    return out


def _levels(path: str, n: int) -> list[str]:
    """'서울>강북지역' → 시도 · 대권역 · 권역(· 지역) n칸, 모자라면 마지막 이름을 되풀이 (손으로 받은 CSV와 같음)."""
    p = path.split(">")
    return p + [p[-1]] * (n - len(p))


def _label(m: pd.Period) -> str:
    return f"{m.year}년 {m.month}월"


def rone_supply_csv(t: pd.DataFrame) -> pd.DataFrame:
    """수급동향 CSV 배치: 0행 = 'No, 지역 ×3, 2021년 1월 …', 1행 = 단위(지수), 2행부터 (번호, 시도, 대권역, 권역, 값 …)."""
    w = t.pivot(index="경로", columns="기준월", values="값").sort_index(axis=1)
    months = list(w.columns)
    head = [["No", "지역", "지역", "지역", *map(_label, months)], ["No", "지역", "지역", "지역", *["지수"] * len(months)]]
    body = [[i + 1, *_levels(p, 3), *w.loc[p].round(1).tolist()] for i, p in enumerate(w.index)]
    return pd.DataFrame(head + body)


def rone_price_csv(t: pd.DataFrame, start: str) -> pd.DataFrame:
    """가격지수 CSV 배치: 달마다 (원자료, 전기대비증감률) 두 열, 0 · 1 · 2행 = 달 · 단위 · 지표구분, 3행부터 (번호, 시도, 대권역, 권역, 지역, 값 …)."""
    w = t.pivot(index="경로", columns="기준월", values="값").sort_index(axis=1)
    chg = w.pct_change(axis=1) * 100
    months = [m for m in w.columns if m >= pd.Period(start, "M")]
    head = [["No", "지역", "지역", "지역", "지역"] for _ in range(3)]
    for m in months:
        head[0] += [_label(m)] * 2
        head[1] += ["지수"] * 2
        head[2] += ["원자료", "전기대비증감률"]
    body = []
    for i, p in enumerate(w.index):
        vals = [v for m in months for v in (round(w.at[p, m], 2), round(chg.at[p, m], 2))]
        body.append([i + 1, *_levels(p, 4), *vals])
    return pd.DataFrame(head + body)


def rone(snap: Path) -> None:
    before = str(pd.Period(RONE_START, "M") - 1)  # 첫 달 증감률용
    for sid, name in RONE_SUPPLY.items():
        _write_rone(rone_supply_csv(rone_table(sid, RONE_START)), snap / EXT / name)
    for sid, name in RONE_PRICE.items():
        _write_rone(rone_price_csv(rone_table(sid, before), RONE_START), snap / EXT / name)


def _write_rone(df: pd.DataFrame, path: Path) -> None:
    df.to_csv(path, index=False, header=False, encoding="utf-8-sig")
    print(f"  R-ONE {path.name}: {df.iloc[0, -1]}까지", flush=True)


# ── ECOS ─────────────────────────────────────────────────────────────────
ECOS_URL = "https://ecos.bok.or.kr/api/StatisticSearch"
RATE_START = "202012"  # 손으로 받은 CSV와 같은 시작 (apt_core.features.rate.START)


def ecos_series(table: str, items: list[str], start: str, end: str) -> pd.Series:
    """월별 값 (index = 'YYYY-MM')."""
    k = key("KSKILL_BOK_ECOS_API_KEY")
    url = "/".join([ECOS_URL, k, "json", "kr", "1", "10000", table, "M", start, end, *items])
    j = get(url).json()
    if "StatisticSearch" not in j:
        raise RuntimeError(f"ECOS {table} {items}: {j.get('RESULT', j)}")
    rows = j["StatisticSearch"]["row"]
    return pd.Series({f"{r['TIME'][:4]}-{r['TIME'][4:]}": float(r["DATA_VALUE"]) for r in rows}).sort_index()


def _rate_csv(table_name: str, rows: dict[str, pd.Series], unit: str) -> pd.DataFrame:
    """ECOS 화면에서 받던 CSV 배치: 통계표 · 계정항목 · 단위 · 변환 + 'YYYY/MM' 열."""
    months = sorted(set().union(*[s.index for s in rows.values()]))
    out = pd.DataFrame([[table_name, name, unit, "원자료", *[s.get(m) for m in months]] for name, s in rows.items()])
    out.columns = ["통계표", "계정항목", "단위", "변환", *[m.replace("-", "/") for m in months]]
    return out


def _bok_xlsx(title: str, s: pd.Series, path: Path) -> None:
    """한국은행 차트 엑셀 배치: 7행 머리 + 8행부터 (YYYY-MM, 값). apt_core clean_bok가 8행부터 두 열을 읽는다."""
    head = [[title, None], ["주석", None], ["출처", "ECOS"], ["범례명", title], ["단위", "(Index)"], ["주기", "월"], ["기간", f"{s.index[0]} ~ {s.index[-1]}"]]
    pd.DataFrame(head + [[m, v] for m, v in s.items()]).to_excel(path, header=False, index=False)


def ecos(snap: Path, end: pd.Period) -> None:
    e = end.strftime("%Y%m")
    base = ecos_series("722Y001", ["0101000"], RATE_START, e)
    _rate_csv("1.3.1. 한국은행 기준금리 및 여수신금리", {"한국은행 기준금리": base}, "연%").to_csv(
        snap / EXT / "한국은행_기준금리.csv", index=False, encoding="utf-8-sig"
    )
    loan = {"주택담보대출": ecos_series("121Y006", ["BECBLA0302"], RATE_START, e), "전세자금대출": ecos_series("121Y006", ["BECBLA03041"], RATE_START, e)}
    _rate_csv("1.3.3.2.1. 예금은행 대출금리(신규취급액 기준)", loan, "연리%").to_csv(
        snap / EXT / "mortgage_rent_loan_rate_monthly.csv", index=False, encoding="utf-8-sig"
    )
    # 소비자동향조사 511Y002: CSI 코드 × 분류(99988 = 전체)
    _bok_xlsx("주택가격전망CSI", ecos_series("511Y002", ["FMFB", "99988"], "201301", e), snap / EXT / "주택가격전망CSI와 미분양주택.xlsx")
    _bok_xlsx("소비자심리지수(CCSI)", ecos_series("511Y002", ["FME", "99988"], "200807", e), snap / EXT / "소비자심리지수(CCSI).xlsx")
    print(f"  ECOS: 기준금리 ~{base.index[-1]}, 대출금리 ~{loan['주택담보대출'].index[-1]}", flush=True)


# ── KOSIS (01b · 05a 이식) ───────────────────────────────────────────────
KOSIS = "https://kosis.kr/openapi"
SEOUL_GU = [
    "종로구", "중구", "용산구", "성동구", "광진구", "동대문구", "중랑구", "성북구", "강북구", "도봉구", "노원구", "은평구", "서대문구", "마포구",
    "양천구", "강서구", "구로구", "금천구", "영등포구", "동작구", "관악구", "서초구", "강남구", "송파구", "강동구",
]  # fmt: skip


def kosis_get(path: str, **params):
    data = get(f"{KOSIS}/{path}", {"apiKey": key("KSKILL_KOSIS_API_KEY"), "format": "json", "jsonVD": "Y", **params}).json()
    if isinstance(data, dict) and data.get("err"):
        if data["err"] == "30":  # 결과 없음
            return []
        raise RuntimeError(f"KOSIS 오류 {data.get('err')}: {data.get('errMsg')}")
    return data


# 01b: 부동산원 주간 아파트 매매 · 전세지수(구), 수급동향(서울 권역)
WEEKLY_INDEX = {"DT_304004_WEEK_002_C": "apt_sale_index_weekly_gu.csv", "DT_304004_WEEK_004_C": "apt_jeonse_index_weekly_gu.csv"}
WEEKLY_SD, WEEKLY_SD_OUT = "DT_304004_WEEK_013_C", "apt_supply_demand_weekly_seoul.csv"
GU_CODE = {
    "a7010101": "종로구", "a7010102": "중구", "a7010103": "용산구", "a7010201": "성동구", "a7010202": "광진구",
    "a7010203": "동대문구", "a7010204": "중랑구", "a7010205": "성북구", "a7010206": "강북구", "a7010207": "도봉구",
    "a7010208": "노원구", "a7010301": "은평구", "a7010302": "서대문구", "a7010303": "마포구", "a7020101": "양천구",
    "a7020102": "강서구", "a7020103": "구로구", "a7020104": "금천구", "a7020105": "영등포구", "a7020106": "동작구",
    "a7020107": "관악구", "a7020201": "서초구", "a7020202": "강남구", "a7020203": "송파구", "a7020204": "강동구",
}  # fmt: skip
SD_REGION = {"a5": "서울", "a502": "도심권", "a503": "동북권", "a504": "서북권", "a506": "서남권", "a507": "동남권"}


def _weekly_fetch(tbl: str, code: str, end_year: int) -> list:
    periods = [("20200101", "20231231"), ("20240101", f"{end_year}1231")]  # 한 번에 받는 셀 수 제한
    data = []
    for s, e in periods:
        data += kosis_get(
            "Param/statisticsParameterData.do", method="getList", orgId="408", tblId=tbl, prdSe="IR", startPrdDe=s, endPrdDe=e, itmId="ALL", objL1=code
        )
        time.sleep(0.2)
    return data


def _region_names(tbl: str, obj_id: str) -> pd.Series:
    meta = pd.DataFrame(kosis_get("statisticsData.do", method="getMeta", type="ITM", orgId="408", tblId=tbl))
    return meta[meta["OBJ_ID"].eq(obj_id)].set_index("ITM_ID")["ITM_NM"]


def weekly(snap: Path, end: pd.Period) -> None:
    out_dir, today = snap / EXT / "rone_weekly", date.today().isoformat()
    for tbl, name in WEEKLY_INDEX.items():
        names = _region_names(tbl, "region")
        for code, gu in GU_CODE.items():  # 코드 ↔ 이름 확인 (예: a7020202 = 강남)
            assert gu.startswith(names[code].rstrip("구")) or names[code] == gu, (code, names[code], gu)
        rows = [
            {"자치구": gu, "주": x["PRD_DE"], "지수": float(x["DT"]), "단위": x.get("UNIT_NM")}
            for code, gu in GU_CODE.items()
            for x in _weekly_fetch(tbl, code, end.year)
        ]
        out = pd.DataFrame(rows).drop_duplicates(["자치구", "주"]).sort_values(["자치구", "주"])
        assert out.groupby("자치구").size().nunique() == 1, "구마다 주 수가 다름"
        out.assign(수집일=today).to_csv(out_dir / name, index=False, encoding="utf-8-sig")
        print(f"  주간 {name}: ~{out['주'].max()}", flush=True)
    names = _region_names(WEEKLY_SD, "region_2")
    for code, region in SD_REGION.items():
        assert names[code] == region, (code, names[code], region)
    rows = [
        {"권역": r, "주": x["PRD_DE"], "항목": x["ITM_NM"], "값": float(x["DT"])}
        for code, r in SD_REGION.items()
        for x in _weekly_fetch(WEEKLY_SD, code, end.year)
    ]
    sd = (
        pd.DataFrame(rows)
        .drop_duplicates(["권역", "주", "항목"])
        .pivot(index=["권역", "주"], columns="항목", values="값")
        .reset_index()[["권역", "주", "매매수급", "전세수급"]]
    )
    assert sd.groupby("권역").size().nunique() == 1, "권역마다 주 수가 다름"
    sd.sort_values(["권역", "주"]).assign(수집일=today).to_csv(out_dir / WEEKLY_SD_OUT, index=False, encoding="utf-8-sig")


# 05a: 인구 · 가구 · 이동 · 매입자 · 주택총조사 (서울 + 25개 구)
MAX_CELLS = 40_000


def _seoul_codes(m: pd.DataFrame) -> tuple[str, list[str]]:
    region = m[m["OBJ_ID"].ne("ITEM") & m["OBJ_NM"].str.contains("행정구역")]
    obj_id = region["OBJ_ID"].iloc[0]
    seoul = region[region["ITM_NM"].eq("서울특별시")]["ITM_ID"].iloc[0]
    under = region[region["ITM_ID"].str.startswith(seoul) & region["ITM_NM"].isin(SEOUL_GU)]
    if len(under) != 25:  # 주민등록 표처럼 구 코드가 시도 코드로 시작하지 않는 경우
        under = region[region["ITM_ID"].str.match(r"^11\d{3}$") & region["ITM_NM"].isin(SEOUL_GU)]
    assert len(under) == 25, (obj_id, len(under))
    return obj_id, [seoul] + under["ITM_ID"].tolist()


def _kosis_table(org, tbl, prd_se, start, end, item_ids=None) -> pd.DataFrame:
    m = pd.DataFrame(kosis_get("statisticsData.do", method="getMeta", type="ITM", orgId=org, tblId=tbl))
    region_obj, regions = _seoul_codes(m)
    items = item_ids or m.loc[m["OBJ_ID"].eq("ITEM"), "ITM_ID"].tolist()
    others = [o for o in m["OBJ_ID"].unique() if o not in ("ITEM", region_obj)]  # 지역 외 분류(연령 · 매입자거주지 등)는 전체
    obj_params, cells = {}, len(regions) * len(items)
    for i, obj in enumerate([region_obj] + others, 1):
        codes = regions if obj == region_obj else m.loc[m["OBJ_ID"].eq(obj), "ITM_ID"].tolist()
        obj_params[f"objL{i}"] = "+".join(codes)
        if obj != region_obj:
            cells *= len(codes)
    if prd_se == "M":
        periods = [p.strftime("%Y%m") for p in pd.period_range(pd.Period(start, "M"), pd.Period(end, "M"), freq="M")]
    else:
        periods = [str(y) for y in range(int(start), int(end) + 1)]
    chunk, rows = max(1, MAX_CELLS // cells), []
    for i in range(0, len(periods), chunk):
        part = periods[i : i + chunk]
        rows += kosis_get(
            "Param/statisticsParameterData.do",
            method="getList",
            orgId=org,
            tblId=tbl,
            itmId="+".join(items),
            prdSe=prd_se,
            startPrdDe=part[0],
            endPrdDe=part[-1],
            **obj_params,
        )
        time.sleep(0.3)
    return pd.DataFrame(rows).assign(collected=date.today().strftime("%Y%m%d"))


def demographics(snap: Path, end: pd.Period) -> None:
    me = f"{end.year}12"  # 끝은 넉넉히: KOSIS가 있는 달까지만 준다
    tables = [
        ("101", "DT_1B040A3", "M", "201801", me, ["T20"]),
        ("101", "DT_1B040B3", "M", "201801", me, ["T1"]),
        ("101", "DT_1B04006", "M", "201801", me, ["T2"]),
        ("101", "DT_1B26001_A01", "M", "201801", me, None),
        ("408", "DT_408_2006_S0065", "M", "201801", me, None),
        ("408", "DT_408_2006_S0077", "M", "201901", me, None),
        ("101", "DT_1JU1501", "Y", "2015", str(end.year - 1), ["T10", "T30"]),
    ]
    for org, tbl, prd, start, e, items in tables:
        d = _kosis_table(org, tbl, prd, start, e, items)
        d.to_parquet(snap / EXT / "kosis" / f"{tbl}.parquet", index=False)
        print(f"  KOSIS {tbl}: ~{d['PRD_DE'].max()}", flush=True)
