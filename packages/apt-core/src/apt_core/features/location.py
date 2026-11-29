"""위치 Feature 4개 (06_feature_merge 셀 14 ~ 16 이식, 레지스트리 source = 06_location(시점)).

| Feature | 원천 | 시점 규칙 |
|---|---|---|
| 역세권거리_m | 역 목록(`subway_stations.xlsx`) | 기간 중 개통 역(`OPENED`)은 개통일 ≤ 계약일인 거래에만 |
| 역출입구거리_m | 서울 T-Data 출입구 좌표 (출입구 없는 역은 역 좌표) | 출입구는 최근접 역의 개통일을 이어받음 |
| 대규모점포거리_m | 지방행정 인허가 대규모점포 + 좌표 보완 | 계약월 1일에 영업 중 (인허가 ≤ 그날, 폐업 · 취소 · 휴업 아님), 1m 미만은 0 |
| 주요일자리거리_m | 서울 상권분석 직장인구 (행정동) | 분기마다 직장인구 상위 10개 행정동, 분기 시작 + 5개월부터 사용 |

유치원거리_m(ablation, 현재 목록이라 폐원 누락)은 모델 입력이 아니라 옮기지 않았다.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.neighbors import BallTree

EARTH_RADIUS_M = 6_371_000
COLUMNS = ["역세권거리_m", "대규모점포거리_m", "역출입구거리_m", "주요일자리거리_m"]
OPENED = {  # (노선명 포함 문자열, 역사명) → 개통일. 노트북 셀 14 그대로
    ("신림선", None): "2022-05-28",
    ("8호선", "남위례"): "2021-12-18",
    ("8호선", "암사역사공원"): "2024-08-10", ("8호선", "장자호수공원"): "2024-08-10",
    ("8호선", "구리(구리전통시장)"): "2024-08-10", ("8호선", "동구릉"): "2024-08-10",
    ("광역철도 8호선", "다산역"): "2024-08-10", ("광역철도 8호선", "별내역"): "2024-08-10",
    ("진접선", None): "2022-03-19",
}
ENTRANCE_MAX_M = 500
STORE_MANUAL_DROP = [("통일상가", "장충단로13길 20"), ("(주)공항시장", None)]   # V1 수동 제외 (주소 오류)
JOB_TOP_N = 10
JOB_USABLE_AFTER_MONTHS = 5     # 분기 종료 2개월 뒤 갱신 → 분기 시작 + 5개월
MAX_JOB_STALE_MONTHS = 4        # 추정: 분기 갱신(3개월) + 1개월 여유. 넘으면 직장인구 갱신이 멈춘 것
MAX_STORE_STALE_DAYS = 62       # 추정: 대규모점포 목록 월 1회 갱신(스냅숏) + 1개월 여유, 목록의 최종수정시점 최댓값 기준


def _nearest_m(lat, lon, pts: pd.DataFrame) -> np.ndarray:
    tree = BallTree(np.radians(pts[["위도", "경도"]].to_numpy(float)), metric="haversine")
    d, _ = tree.query(np.radians(np.column_stack([np.asarray(lat, float), np.asarray(lon, float)])), k=1)
    return d[:, 0] * EARTH_RADIUS_M


def stations(raw: pd.DataFrame) -> pd.DataFrame:
    """역 목록 → 위도 · 경도 · 개통일(기간 중 개통 역만, 나머지 NaT)."""
    s = raw.rename(columns={"역위도": "위도", "역경도": "경도"}).copy()
    s["개통일"] = pd.NaT
    for (line, name), day in OPENED.items():
        mask = s["노선명"].astype(str).str.contains(line) & (s["역사명"].eq(name) if name else True)
        if not mask.any():
            raise ValueError(f"개통일 표의 역이 역 목록에 없음: {line} {name}")
        s.loc[mask, "개통일"] = pd.Timestamp(day)
    return s


def entry_points(entrances: pd.DataFrame, st: pd.DataFrame, known_ids) -> pd.DataFrame:
    """출입구(최근접 역 개통일 이어받음, 500m 넘게 먼 출입구 제외) + 출입구 자료가 없는 역의 역 좌표.
    known_ids = 역 목록 · OPENED를 마지막으로 맞춘 때의 출입구 역 ID (`data/external/subway_station_ids_v2.csv`).
    처음 보는 역 ID = 새로 개통한 역 → 역 목록에 없으면 거리가 조용히 길어지고, 개통일 없이 넣으면 학습에 미래가 섞인다 → 실패."""
    new = sorted(set(entrances["지하철역ID"].astype(str)) - set(map(str, known_ids)))
    if new:
        raise ValueError(f"처음 보는 지하철역ID {new[:5]} (새 역) — 역 목록 · OPENED(개통일) · subway_station_ids_v2.csv를 함께 갱신")
    e = entrances.copy()
    d, i = BallTree(np.radians(st[["위도", "경도"]].to_numpy(float)), metric="haversine").query(
        np.radians(e[["위도", "경도"]].to_numpy(float)), k=1)
    e["역위치"], e["개통일"] = i[:, 0], st["개통일"].to_numpy()[i[:, 0]]
    e = e[d[:, 0] * EARTH_RADIUS_M <= ENTRANCE_MAX_M]   # 좌표 오류 · 역 목록 밖 (V2: 7개)
    no_exit = st.iloc[np.setdiff1d(np.arange(len(st)), e["역위치"].unique())]
    return pd.concat([e[["위도", "경도", "개통일"]], no_exit[["위도", "경도", "개통일"]]], ignore_index=True)


def stores(raw: pd.DataFrame, coords: pd.DataFrame) -> pd.DataFrame:
    """인허가 대규모점포(서울) + 좌표. 상태가 폐업 · 휴업 · 취소인데 날짜가 비면 최종수정시점으로 채운다 (그 전에는 영업).
    좌표 보완 실패 점포는 남겨 두고, 그 점포가 영업 중인 날을 계산하려 하면 compute가 실패한다."""
    seoul = raw["도로명주소"].str.contains("서울특별시", na=False) | raw["지번주소"].str.contains("서울특별시", na=False)
    s = raw[seoul & raw["점포구분명"].eq("대규모점포")].merge(coords[["관리번호", "위도", "경도", "좌표출처"]], on="관리번호",
                                                         how="left", validate="one_to_one")
    for c in ["인허가일자", "폐업일자", "휴업시작일자", "휴업종료일자", "인허가취소일자", "최종수정시점"]:
        s[c] = pd.to_datetime(s[c], errors="coerce")
    for status, col in {"폐업": "폐업일자", "휴업": "휴업시작일자", "취소/말소/만료/정지/중지": "인허가취소일자"}.items():
        miss = s["영업상태명"].eq(status) & s[col].isna()
        s.loc[miss, col] = s.loc[miss, "최종수정시점"]
    drop = pd.Series(False, index=s.index)
    for name, addr in STORE_MANUAL_DROP:
        drop |= s["사업장명"].eq(name) & (s["도로명주소"].str.contains(addr, na=False) if addr else True)
    return s[~drop].reset_index(drop=True)


def _active_stores(s, day):
    closed = s["폐업일자"].notna() & (s["폐업일자"] <= day)
    cancelled = s["인허가취소일자"].notna() & (s["인허가취소일자"] <= day)
    suspended = s["휴업시작일자"].notna() & (s["휴업시작일자"] <= day) & (s["휴업종료일자"].isna() | (s["휴업종료일자"] > day))
    act = s[(s["인허가일자"] <= day) & ~closed & ~cancelled & ~suspended]
    bad = act[act["좌표출처"].eq("실패") | act["위도"].isna()]
    if len(bad):
        raise ValueError(f"{day.date()}에 영업 중인데 좌표가 없는 점포: {bad['사업장명'].tolist()[:5]} — 좌표 보완(06b) 필요")
    return act


def job_quarters(workplace: pd.DataFrame, admin_area: pd.DataFrame) -> pd.DataFrame:
    """분기 · 사용가능일 · 상위 10개 행정동 좌표 (위도 · 경도 배열). 행정동 좌표는 EPSG:5181 → WGS84."""
    from pyproj import Transformer
    lon, lat = Transformer.from_crs("EPSG:5181", "EPSG:4326", always_xy=True).transform(
        admin_area["엑스좌표_값"].to_numpy(), admin_area["와이좌표_값"].to_numpy())
    xy = pd.DataFrame({"위도": lat, "경도": lon}, index=admin_area["행정동_코드"].astype(str))
    rows = []
    for q in sorted(workplace["기준_년분기_코드"].astype(str).unique()):
        w = workplace[workplace["기준_년분기_코드"].astype(str).eq(q)]
        top = sorted(w.groupby("행정동_코드")["총_직장_인구_수"].mean().nlargest(JOB_TOP_N).index.astype(str))
        start = pd.Timestamp(int(q[:4]), 3 * int(q[4]) - 2, 1)
        rows.append({"분기": q, "사용가능일": start + pd.DateOffset(months=JOB_USABLE_AFTER_MONTHS), "지점": xy.loc[top]})
    return pd.DataFrame(rows)


def compute(rows: pd.DataFrame, st: pd.DataFrame, entries: pd.DataFrame, store_table: pd.DataFrame,
            quarters: pd.DataFrame, date_col: str = "계약일자") -> pd.DataFrame:
    """rows: 위도 · 경도 · 계약일자(서빙은 기준일). 반환: rows와 같은 인덱스의 위치 Feature 4개."""
    day = pd.to_datetime(rows[date_col]).astype("datetime64[ns]")
    lat, lon = rows["위도"].to_numpy(float), rows["경도"].to_numpy(float)
    out = pd.DataFrame(index=rows.index, columns=COLUMNS, dtype=float)

    # 역 · 출입구: 개통일 사이 구간마다 그때 운영한 지점만 (개통일 당일 포함)
    cuts = np.array(sorted(st["개통일"].dropna().unique()), dtype="datetime64[ns]")
    seg = np.searchsorted(cuts, day.to_numpy(), side="right")
    for k in np.unique(seg):
        m = seg == k
        start = cuts[k - 1] if k else None   # 이 구간의 시작 = 직전 개통일
        for col, pts in (("역세권거리_m", st), ("역출입구거리_m", entries)):
            act = pts[pts["개통일"].isna() | (pts["개통일"] <= start)] if k else pts[pts["개통일"].isna()]
            out.loc[m, col] = _nearest_m(lat[m], lon[m], act)

    # 대규모점포: 계약월 1일 영업 중
    fresh = store_table["최종수정시점"].max()
    month = day.dt.to_period("M").dt.to_timestamp()
    if (late := (month.max() - fresh).days) > MAX_STORE_STALE_DAYS:
        raise ValueError(f"대규모점포 목록이 {late}일 지남 (최종수정 {fresh.date()}) — 목록 갱신 필요")
    for mth in month.unique():
        m = (month == mth).to_numpy()
        d = _nearest_m(lat[m], lon[m], _active_stores(store_table, mth))
        out.loc[m, "대규모점포거리_m"] = np.where(d < 1, 0, d)

    # 주요 일자리: 계약일에 사용 가능한 마지막 분기
    usable = quarters["사용가능일"].to_numpy(dtype="datetime64[ns]")
    qi = np.searchsorted(usable, day.to_numpy(), side="right") - 1
    if (qi < 0).any():
        raise ValueError(f"직장인구 분기 자료가 없는 날짜: {day[qi < 0].min().date()}")
    last = pd.Timestamp(usable[-1])
    stale = int(((day.dt.year - last.year) * 12 + day.dt.month - last.month).max())
    if stale >= MAX_JOB_STALE_MONTHS:
        raise ValueError(f"직장인구 마지막 분기({quarters['분기'].iloc[-1]}) 사용 시작 후 {stale}개월 — 갱신 필요")
    for k in np.unique(qi):
        m = qi == k
        out.loc[m, "주요일자리거리_m"] = _nearest_m(lat[m], lon[m], quarters["지점"].iloc[k])
    return out
