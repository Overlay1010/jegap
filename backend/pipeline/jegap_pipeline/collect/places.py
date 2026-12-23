"""위치: 대규모점포(행안부 인허가 API) · 좌표 보완(06b 이식) · 직장인구(서울 열린데이터 API) · 거래 주소 지오코딩(카카오).

- 대규모점포 · 직장인구는 지금까지 손으로 받던 CSV와 같은 열 이름 · 인코딩(cp949)으로 쓴다 → apt-core 읽기 함수 그대로.
  대규모점포는 전국 목록을 그대로 둔다 (읽기 함수가 주소로 서울만 고름).
- 지오코딩은 V1(01 노트북 셀 40 · 44)과 같은 카카오 주소 검색 첫 결과. 주소로 못 찾으면 '서울 {구} {단지명}' 키워드 검색 (새 단지 대비, 쓴 주소는 출력).
"""

from __future__ import annotations

import re
import time
from pathlib import Path

import pandas as pd
from apt_core.features import base
from pyproj import Transformer

from jegap_pipeline.collect import EXT, PROC, ROOT, get, key

# ── 대규모점포 ────────────────────────────────────────────────────────────
STORE_URL = "https://apis.data.go.kr/1741000/large_scale_retail_stores/info"
STORE_KO = {
    "OPN_ATMY_GRP_CD": "개방자치단체코드", "MNG_NO": "관리번호", "LCPMT_YMD": "인허가일자", "LCPMT_RTRCN_YMD": "인허가취소일자",
    "SALS_STTS_NM": "영업상태명", "CLSBIZ_YMD": "폐업일자", "TCBIZ_BGNG_YMD": "휴업시작일자", "TCBIZ_END_YMD": "휴업종료일자",
    "ROBIZ_YMD": "재개업일자", "LCTN_AREA": "소재지면적", "LCTN_ZIP": "소재지우편번호", "ROAD_NM_ZIP": "도로명우편번호", "BPLC_NM": "사업장명",
    "BZSTAT_SE_NM": "업태구분명", "DAT_UPDT_SE": "데이터갱신구분", "DAT_UPDT_PNT": "데이터갱신시점", "ROAD_NM_ADDR": "도로명주소",
    "DTL_SALS_STTS_NM": "상세영업상태명", "DTL_SALS_STTS_CD": "상세영업상태코드", "SALS_STTS_CD": "영업상태코드", "TELNO": "전화번호",
    "STOR_SE_NM": "점포구분명", "CRD_INFO_X": "좌표정보(X)", "CRD_INFO_Y": "좌표정보(Y)", "LOTNO_ADDR": "지번주소", "LAST_MDFCN_PNT": "최종수정시점",
}  # fmt: skip


def store_table() -> pd.DataFrame:
    """전국 목록 (한글 열 이름)."""
    k, rows, page = key("DATA_GO_KR_API_KEY"), [], 1
    while True:
        body = get(STORE_URL, {"serviceKey": k, "pageNo": page, "numOfRows": 1000, "returnType": "json"}).json()["response"]["body"]
        items = body["items"]["item"] if body.get("items") else []
        rows += items
        if not items or len(rows) >= int(body["totalCount"]):
            break
        page += 1
    if len(rows) != int(body["totalCount"]):
        raise ValueError(f"대규모점포 {len(rows)}행 ≠ totalCount {body['totalCount']}")
    d = pd.DataFrame(rows)
    if unknown := set(d.columns) - set(STORE_KO):
        raise ValueError(f"대규모점포 API에 처음 보는 열: {sorted(unknown)} — 열 이름표 갱신")
    return d.rename(columns=STORE_KO)[list(STORE_KO.values())].replace("", None)


def stores(snap: Path) -> None:
    d = store_table()
    d.to_csv(snap / EXT / "large_scale_store.csv", index=False, encoding="cp949", errors="replace")
    print(f"  대규모점포: {len(d)}곳(전국), 최종수정 ~{d['최종수정시점'].max()}", flush=True)
    store_coords(snap, d)


def kakao(endpoint: str, query: str) -> list[dict]:
    time.sleep(0.2)
    return get(
        f"https://dapi.kakao.com/v2/local/search/{endpoint}.json", {"query": query}, headers={"Authorization": f"KakaoAK {key('KAKAO_REST_API_KEY')}"}
    ).json()["documents"]


def _kakao(endpoint: str, query: str) -> tuple[float | None, float | None]:
    docs = kakao(endpoint, query)
    if endpoint == "keyword":
        seoul = [x for x in docs if str(x.get("road_address_name", "")).startswith("서울") or str(x.get("address_name", "")).startswith("서울")]
        docs = seoul or docs
    return (float(docs[0]["y"]), float(docs[0]["x"])) if docs else (None, None)


def _clean_address(a) -> str | None:
    if pd.isna(a):
        return None
    a = re.sub(r"\([^)]*\)", "", str(a).strip())
    return re.sub(r"\s+", " ", a).split(",")[0].strip() or None


def store_coords(snap: Path, raw: pd.DataFrame) -> None:
    """06b 그대로: 서울 대규모점포의 원본 좌표(EPSG:5174), 없거나 서울 밖이면 도로명 → 지번 → 키워드 → 인근 번지 순서로 지오코딩."""
    seoul = raw["도로명주소"].str.contains("서울특별시", na=False) | raw["지번주소"].str.contains("서울특별시", na=False)
    s = raw[seoul & raw["점포구분명"].eq("대규모점포")].copy()
    x, y = pd.to_numeric(s["좌표정보(X)"], errors="coerce"), pd.to_numeric(s["좌표정보(Y)"], errors="coerce")
    s["경도"], s["위도"] = Transformer.from_crs("EPSG:5174", "EPSG:4326", always_xy=True).transform(x.to_numpy(), y.to_numpy())
    s["좌표출처"] = "원본"
    todo = s.index[~(s["위도"].between(37.4, 37.8) & s["경도"].between(126.7, 127.3))]
    for i in todo:
        row, lat, lon, src = s.loc[i], None, None, None
        for ep, q, lab in [
            ("address", _clean_address(row["도로명주소"]), "도로명"),
            ("address", _clean_address(row["지번주소"]), "지번"),
            ("keyword", f"서울 {row['사업장명']}", "키워드"),
        ]:
            if q and (r := _kakao(ep, q))[0] is not None:
                (lat, lon), src = r, lab
                break
        if lat is None and (m := re.match(r"^(.+[로길])\s*(\d+)", _clean_address(row["도로명주소"]) or "")):
            road, num = m.group(1), int(m.group(2))  # 재개발로 건물번호가 사라진 경우: 같은 도로 ±20번 안 가까운 번호
            for dlt in [d for k in range(1, 21) for d in (-k, k)]:
                if num + dlt > 0 and (r := _kakao("address", f"{road} {num + dlt}"))[0] is not None:
                    (lat, lon), src = r, f"인근번지({num + dlt})"
                    break
        s.loc[i, ["위도", "경도", "좌표출처"]] = [lat, lon, src or "실패"]
    s[["관리번호", "사업장명", "영업상태명", "위도", "경도", "좌표출처"]].to_csv(snap / EXT / "large_store_coords.csv", index=False, encoding="utf-8-sig")
    print(f"  점포 좌표: 서울 {len(s)}곳, 지오코딩 {len(todo)}곳 {s.loc[todo, '좌표출처'].value_counts().to_dict()}", flush=True)


# ── 직장인구 ──────────────────────────────────────────────────────────────
WORKPLACE_COLUMNS = [
    "기준_년분기_코드", "행정동_코드", "행정동_코드_명", "총_직장_인구_수", "남성_직장_인구_수", "여성_직장_인구_수",
    *[f"연령대_{a}_직장_인구_수" for a in ("10", "20", "30", "40", "50", "60_이상")],
    *[f"남성연령대_{a}_직장_인구_수" for a in ("10", "20", "30", "40", "50", "60_이상")],
    *[f"여성연령대_{a}_직장_인구_수" for a in ("10", "20", "30", "40", "50", "60_이상")],
]  # fmt: skip
WORKPLACE_API = [
    "STDR_YYQU_CD", "ADSTRD_CD", "ADSTRD_CD_NM", "TOT_WRC_POPLTN_CO", "ML_WRC_POPLTN_CO", "FML_WRC_POPLTN_CO",
    *[f"AGRDE_{a}_WRC_POPLTN_CO" for a in ("10", "20", "30", "40", "50", "60_ABOVE")],
    *[f"MAG_{a}_WRC_POPLTN_CO" for a in ("10", "20", "30", "40", "50", "60_ABOVE")],
    *[f"FAG_{a}_WRC_POPLTN_CO" for a in ("10", "20", "30", "40", "50", "60_ABOVE")],
]  # fmt: skip


def workplace(snap: Path) -> None:
    """서울시 상권분석서비스(직장인구-행정동) OA-22184 = VwsmAdstrdWrcPopltnW. 한 번에 1,000행까지."""
    k, rows, start = key("SEOUL_API_KEY"), [], 1
    while True:
        b = get(f"http://openapi.seoul.go.kr:8088/{k}/json/VwsmAdstrdWrcPopltnW/{start}/{start + 999}/").json()["VwsmAdstrdWrcPopltnW"]
        if b["RESULT"]["CODE"] != "INFO-000":
            raise RuntimeError(f"서울 열린데이터: {b['RESULT']}")
        rows += b["row"]
        if len(rows) >= b["list_total_count"]:
            break
        start += 1000
    d = pd.DataFrame(rows)
    if list(d.columns) != WORKPLACE_API:
        raise ValueError(f"직장인구 API 열이 바뀜: {list(d.columns)}")
    d = d.set_axis(WORKPLACE_COLUMNS, axis=1).sort_values(["기준_년분기_코드", "행정동_코드"]).reset_index(drop=True)
    for c in WORKPLACE_COLUMNS[3:]:
        d[c] = d[c].astype(float).round().astype(int)
    d.to_csv(snap / EXT / "workplace_population.csv", index=False, encoding="cp949")
    print(f"  직장인구: {len(d)}행, 분기 ~{d['기준_년분기_코드'].max()}", flush=True)


# ── 거래 주소 지오코딩 ────────────────────────────────────────────────────
def geocode(snap: Path) -> None:
    """새 거래 원본의 주소 중 캐시에 없는 것만 카카오로 찾아 geocode_cache.csv에 덧붙인다."""
    path = snap / EXT / "geocode_cache.csv"
    cache = pd.read_csv(path, encoding="utf-8-sig")
    hist = base.clean(pd.read_parquet(snap / PROC / "apt_trade_raw.parquet"))
    keys = base.search_address(hist)
    names = hist.assign(_k=keys.to_numpy()).drop_duplicates("_k").set_index("_k")[["시군구명", "단지명"]]
    new, fallback, failed = [], [], []
    for a in sorted(set(keys) - set(cache["검색주소"])):
        lat, lon = _kakao("address", a)
        if lat is None:
            gu, apt = names.loc[a]
            lat, lon = _kakao("keyword", f"서울 {gu} {apt}")
            (fallback if lat is not None else failed).append(a)
        if lat is not None:
            new.append({"검색주소": a, "위도": lat, "경도": lon})
    if new:
        pd.concat([cache, pd.DataFrame(new)], ignore_index=True).to_csv(path, index=False, encoding="utf-8-sig")
    print(f"  지오코딩: 새 주소 {len(new) + len(failed)}곳 (키워드로 찾음 {len(fallback)}, 실패 {len(failed)}) {fallback[:5]} {failed[:5]}", flush=True)
    if failed:
        raise ValueError(f"지오코딩 실패 {len(failed)}곳: {failed[:10]} — 수동 좌표 필요")


# ── 공시가격 중간 표 ──────────────────────────────────────────────────────
def official_lots() -> None:
    """공시가격 호 단위 원본(data/external/official_price, gitignore · 연 1회 수동) → 커밋하는 필지 표 3개. 개발 PC에서 새 공시를 받은 뒤에만:

    uv run python -c "from jegap_pipeline.collect import places; places.official_lots()"
    """
    from apt_core.features import complex as cx

    raw = sorted((ROOT / EXT / "official_price").glob("apt_official_price_seoul_*.parquet"))
    units = pd.concat([cx.official_units(pd.read_parquet(p)) for p in raw], ignore_index=True)
    price_lot, price_band = cx.official_tables(units)
    lots = pd.DataFrame({"lot": units["lot"].unique()})
    mix = cx.unit_mix(units, lots.assign(단지일련번호=lots["lot"])).rename(columns={"단지일련번호": "lot"})
    for name, d in [("official_price_lot_v2", price_lot), ("official_price_band_v2", price_band), ("official_unit_mix_lot", mix)]:
        d.to_parquet(ROOT / PROC / f"{name}.parquet", index=False)


def unit_mix(snap: Path) -> None:
    """새 거래의 단지로 면적 구성 표를 다시 만든다 (없으면 apt_core.sources.build가 멈춘다). 필지마다 미리 계산한 표(official_lots)를 붙인다."""
    from apt_core.features import complex as cx

    cxs = cx.complexes_of(base.clean(pd.read_parquet(snap / PROC / "apt_trade_raw.parquet")))[["단지일련번호", "lot"]]
    mix = cxs.merge(pd.read_parquet(ROOT / PROC / "official_unit_mix_lot.parquet"), on="lot", how="left").drop(columns="lot")
    mix.to_parquet(snap / PROC / "complex_unit_mix_v2.parquet", index=False)
    print(f"  면적 구성 {len(mix):,}단지 (공시에 없는 새 단지 {int(mix['공시_호수_최근'].isna().sum())}곳)", flush=True)
