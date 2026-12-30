"""지하철 이용량 · 상권 매출 · 1인 세대를 아파트와 경기 · 인천 오피스텔 모델에 넣으면 나아지나 (노트북 15가 결과를 읽는다).

    python notebook/capital_apartment/experiments/area_inputs.py dong              # 집 좌표 → 행정동 (카카오, 끊기면 다시 돌린다)
    python notebook/capital_apartment/experiments/area_inputs.py build             # 집 · 계약일마다 값 6칸
    python notebook/capital_apartment/experiments/area_inputs.py run 서울아파트    # · 경기인천아파트 · 경기인천오피스텔 (끝난 학습은 건너뛴다)

결과를 보기 전에 정한 규칙 (2026-12-30)
- 값의 뜻과 쓸 수 있는 때는 노트북 seoul_officetel/03 그대로: 지하철 · 1인 세대 = 두 달 앞 달까지, 매출 = 분기 시작 + 8개월
- 1km 안에 역이 있는데 승하차 자료가 하나도 없으면(신분당선 · 김포골드라인 등) 0이 아니라 빈칸
- 설정 · 난수는 서비스 그대로. 고르기 2024상 · 2024하 · 2025상(그 전달까지의 두 달을 뺀 거래로 한 번 배움) × 난수 2개. 화면에 나오는 중개거래의 평균 오차율
- 고르기 통과: 평균 0.05%p 이상 낮고, 세 묶음 중 두 묶음 이상 낮고, 난수 2개가 같은 방향. 통과한 것 중 가장 낮은 하나만 확인으로
- 확인: 2025하 · 2026상 · 2026-07 ~ 11 × 난수 3개. 0.05%p 이상 낮고, 건물(단지)을 다시 뽑은 95% 구간이 0 아래이고, 세 묶음 모두 나빠지지 않는다
- 1인 세대는 구가 새로 나뉘어 동 번호가 바뀐 달이면 같은 시도의 같은 동 이름으로 잇는다
- 경기 · 인천은 상권 매출 자료가 없어 지하철 · 1인 세대만 본다. 경기 · 인천 아파트 모델은 서울 거래까지 배운다(서비스와 같음)
"""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import lightgbm as lgb
import numpy as np
import pandas as pd
import requests
from dotenv import load_dotenv
from one_vs_region import CONFIG, FEAT, ROOT, table
from sklearn.neighbors import BallTree

sys.path.append(str(ROOT / "notebook/capital_officetel/experiments"))
from offi_one_vs_region import of, shown  # noqa: E402

LOC, OUT = ROOT / "data/external/location", ROOT / "data/snapshots/capital/2026-12/model/area_inputs"
SEOUL = ROOT / "data/snapshots/capital/2026-12/model/one_vs_seoul_monthly/seoul_rows.parquet"
PICK = {"2024상": ("2024-01", "2024-06"), "2024하": ("2024-07", "2024-12"), "2025상": ("2025-01", "2025-06")}
SUB, SALE, ONE = ["승하차_1km", "아침하차비율_1km"], ["매출_500m", "청년매출비율_500m", "심야매출비율_500m"], ["1인세대비율"]
SETS = {
    "서울아파트": {"지금": [], "지하철": SUB, "매출": SALE, "1인세대": ONE, "모두": SUB + SALE + ONE},
    "경기인천아파트": {"지금": [], "지하철+1인세대": SUB + ONE},
    "경기인천오피스텔": {"지금": [], "지하철": SUB, "1인세대": ONE, "모두": SUB + ONE},
}


def homes() -> pd.DataFrame:
    """집(단지 · 건물)마다 좌표."""
    s = pd.read_parquet(SEOUL, columns=["단지일련번호", "위도", "경도"]).assign(꼴="아파트")
    c = pd.read_parquet(FEAT / "apt_trade_features.parquet", columns=["단지일련번호", "위도", "경도"]).assign(꼴="아파트")
    o = pd.read_parquet(FEAT / "offi_rows.parquet", columns=["건물", "위도", "경도"]).rename(columns={"건물": "단지일련번호"}).assign(꼴="오피스텔")
    d = pd.concat([s, c, o]).dropna().astype({"단지일련번호": str})
    return d.drop_duplicates(["꼴", "단지일련번호"]).rename(columns={"단지일련번호": "집"}).reset_index(drop=True)


def dong() -> None:
    path, h = OUT / "dong.csv", homes()
    done = pd.read_csv(path, dtype=str, encoding="utf-8-sig") if path.exists() else pd.DataFrame(columns=["경도", "위도", "행정기관코드", "행정동"])
    xy = h[["경도", "위도"]].astype(str).drop_duplicates()
    left = xy.merge(done[["경도", "위도"]], how="left", indicator=True).query("_merge == 'left_only'")[["경도", "위도"]]
    load_dotenv(ROOT / ".env")
    web = requests.Session()
    web.headers["Authorization"] = "KakaoAK " + os.environ["KAKAO_REST_API_KEY"]

    def ask(p):
        for wait in (1, 3, 10, None):
            r = web.get("https://dapi.kakao.com/v2/local/geo/coord2regioncode.json", params={"x": p[0], "y": p[1]}, timeout=20)
            if r.ok or wait is None:
                break
            time.sleep(wait)
        r.raise_for_status()
        v = [d for d in r.json()["documents"] if d["region_type"] == "H"]
        return (*p, *((v[0]["code"], v[0]["region_3depth_name"]) if v else ("", "")))

    print("남은 좌표", len(left), flush=True)
    for part in np.array_split(left.to_numpy(), max(1, len(left) // 1000)):
        with ThreadPoolExecutor(6) as ex:
            done = pd.concat([done, pd.DataFrame(list(ex.map(ask, part)), columns=done.columns)], ignore_index=True)
        done.to_csv(path, index=False, encoding="utf-8-sig")
        print(len(done), flush=True)


def households() -> pd.DataFrame:
    path = OUT / "household.parquet"
    if not path.exists():
        out = []
        for p in (LOC / "raw/household").iterdir():
            for enc in ("utf-8-sig", "cp949"):
                try:
                    d = pd.read_csv(p, encoding=enc, dtype=str)
                    break
                except UnicodeDecodeError:
                    continue
            d = d[d["시도명"].isin(["서울특별시", "경기도", "인천광역시"])]
            n = d[["전체세대수", "1인세대"]].apply(lambda s: pd.to_numeric(s.str.replace(",", "")))
            month = d["기준연월"].str.replace(r"\D", "", regex=True).str[:6]
            out.append(pd.DataFrame({"월": month, "행정기관코드": d["행정기관코드"].str.strip(), "시도": d["행정기관코드"].str[:2], "행정동": d["읍면동명"], "1인세대비율": n["1인세대"] / n["전체세대수"].where(n["전체세대수"] > 0)}))
        pd.concat(out).drop_duplicates(["월", "행정기관코드"]).to_parquet(path, index=False)
    return pd.read_parquet(path)


RENAMED = {"서울역": "서울", "뚝섬유원지": "자양", "당고개": "불암산", "지제": "평택지제", "화전": "한국항공대", "신길온천": "능길"}  # 옛 이름 → 지금


def norm(s: pd.Series, line: pd.Series) -> pd.Series:
    """역 이름 맞추기. 양평만 5호선과 중앙선이 다른 역이다."""
    n = s.astype(str).str.replace(r"\(.*?\)", "", regex=True).str.strip()
    n = n.where(n.eq("서울역"), n.str.replace(r"역$", "", regex=True))
    n = n.replace(RENAMED)
    return n.mask(n.eq("양평") & line.astype(str).str.contains("중앙"), "양평(중앙선)")


def build() -> None:
    """집 × 달 표를 만들고 (집, 계약월)로 찾을 수 있게 저장한다."""
    h = homes()
    at = np.radians(h[["위도", "경도"]].to_numpy(float))
    months = pd.period_range("2021-01", "2026-11", freq="M")

    def ring(points, km, tables):
        w = np.zeros((len(h), len(points)), np.float32)
        for i, j in enumerate(BallTree(np.radians(points), metric="haversine").query_radius(at, km / 6371)):
            w[i, j] = 1
        return w.sum(1), {k: w @ v.to_numpy(np.float32) for k, v in tables.items()}

    st = pd.read_parquet(ROOT / "data/capital/stations.parquet")
    st = st[st["위도"].between(36.7, 38.3) & st["경도"].between(126.2, 128)]  # 전국 목록이라 부산 · 대전의 같은 이름을 뺀다
    st["역"] = norm(st["역사명"], st["노선명"])
    st = st.groupby("역")[["위도", "경도"]].agg(["mean", np.ptp])
    assert (st.xs("ptp", axis=1, level=1).max(axis=1) < 0.012).all()  # 1km 넘게 떨어진 같은 이름이 없다
    st = st.xs("mean", axis=1, level=1)
    z = pd.read_parquet(LOC / "subway_monthly.parquet")
    z["역"], z["USE_MM"] = norm(z["역"], z["SBWY_ROUT_LN_NM"]), z["USE_MM"].astype(str)
    print("승하차 역", z["역"].nunique(), "좌표 없는 것", sorted(set(z["역"]) - set(st.index)))
    z = z[z["역"].isin(st.index)]
    piv = {k: z.pivot_table(index="역", columns="USE_MM", values=k, aggfunc="sum", fill_value=0) for k in ("전체", "아침승차", "아침하차")}
    have, s = ring(st.loc[piv["전체"].index].to_numpy(), 1, piv)
    any_, _ = ring(st.to_numpy(), 1, {})
    share, morning = s["전체"] / piv["전체"].sum().to_numpy() * 1e4, s["아침하차"] / np.where(s["아침하차"] + s["아침승차"] > 0, s["아침하차"] + s["아침승차"], np.nan)
    share[(have == 0) & (any_ > 0)] = np.nan
    print("역은 가까운데 자료가 없는 집 %", round(((have == 0) & (any_ > 0)).mean() * 100, 1))

    from pyproj import Transformer

    area = pd.read_parquet(LOC / "raw/trdar_area.parquet").drop_duplicates("TRDAR_CD").set_index("TRDAR_CD")
    lon, lat = Transformer.from_crs("EPSG:5181", "EPSG:4326", always_xy=True).transform(area["XCNTS_VALUE"].astype(float).to_numpy(), area["YDNTS_VALUE"].astype(float).to_numpy())
    area = pd.DataFrame({"위도": lat, "경도": lon}, index=area.index)
    a = pd.concat([pd.read_parquet(p) for p in (LOC / "raw").glob("sales_*.parquet")]).drop_duplicates()
    a = a[a["TRDAR_CD"].isin(area.index)]
    amt = [c for c in a if c.endswith("_SELNG_AMT")]
    a = a.groupby(["STDR_YYQU_CD", "TRDAR_CD"])[amt].sum().reset_index()
    a = a.assign(
        매출=a["THSMON_SELNG_AMT"], 청년=a["AGRDE_20_SELNG_AMT"] + a["AGRDE_30_SELNG_AMT"], 개인=a[[c for c in amt if c.startswith("AGRDE_")]].sum(axis=1),
        심야=a["TMZON_21_24_SELNG_AMT"] + a["TMZON_00_06_SELNG_AMT"], 시간합=a[[c for c in amt if c.startswith("TMZON_")]].sum(axis=1),
    )  # fmt: skip
    sale = {k: a.pivot_table(index="TRDAR_CD", columns="STDR_YYQU_CD", values=k, aggfunc="sum", fill_value=0) for k in ("매출", "청년", "개인", "심야", "시간합")}
    _, m = ring(area.loc[sale["매출"].index].to_numpy(), 0.5, sale)
    ratio = lambda p, q: p / np.where(q > 0, q, np.nan)  # noqa: E731
    quarters = [str(c) for c in sale["매출"].columns]

    g = pd.read_csv(OUT / "dong.csv", dtype=str, encoding="utf-8-sig")
    g = h.assign(경도=h["경도"].astype(str), 위도=h["위도"].astype(str)).merge(g, on=["경도", "위도"], how="left", validate="many_to_one")
    hh = households()
    one = hh.pivot(index="행정기관코드", columns="월", values="1인세대비율")
    name = hh.dropna(subset=["행정동"]).drop_duplicates(["시도", "행정동", "월"], keep=False).pivot(index=["시도", "행정동"], columns="월", values="1인세대비율")
    col = list(one.columns)
    old = name.reindex(pd.MultiIndex.from_arrays([g["행정기관코드"].str[:2], g["행정동"]])).reindex(columns=col).to_numpy()
    one = one.reindex(g["행정기관코드"]).to_numpy()
    print("동 번호가 바뀌어 이름으로 이은 값 %", round((np.isnan(one) & ~np.isnan(old)).mean() * 100, 1))
    one = np.where(np.isnan(one), old, one)  # 구가 새로 나뉘면 동 번호가 바뀐다. 시도 안에서 하나뿐인 이름만 잇는다
    seoul = h["집"].str[:2].eq("11").to_numpy()  # 매출은 서울 상권만 있다
    out = []
    for c in months:
        mm, q = (c - 2).strftime("%Y%m"), (c - 8).asfreq("Q")
        d = {"집": h["집"], "꼴": h["꼴"], "월": str(c)}
        i = list(piv["전체"].columns).index(mm) if mm in piv["전체"].columns else None
        d["승하차_1km"], d["아침하차비율_1km"] = (share[:, i], morning[:, i]) if i is not None else (np.nan, np.nan)
        j = quarters.index(f"{q.year}{q.quarter}") if f"{q.year}{q.quarter}" in quarters else None
        v = (m["매출"][:, j] / sale["매출"].iloc[:, j].sum() * 1e4, ratio(m["청년"][:, j], m["개인"][:, j]), ratio(m["심야"][:, j], m["시간합"][:, j])) if j is not None else (np.nan,) * 3
        for k, e in zip(SALE, v, strict=True):
            d[k] = np.where(seoul, e, np.nan)
        past = [k for k, w in enumerate(col) if w <= mm]
        d["1인세대비율"] = pd.DataFrame(one[:, past[-3:]]).ffill(axis=1).iloc[:, -1].to_numpy() if past else np.nan  # 빠진 달은 앞 달
        out.append(pd.DataFrame(d))
    d = pd.concat(out, ignore_index=True)
    d.to_parquet(OUT / "area.parquet", index=False)
    d["시도"] = d["집"].str[:2]
    print((d[d["월"].ge("2024-01")].groupby(["꼴", "시도"])[SUB + SALE + ONE].agg(lambda s: s.notna().mean() * 100)).round(1).to_string())
    print(d[SUB + SALE + ONE].describe().round(3).to_string())


def load(name: str):
    """열쇠(집 · 계약월 · 잴지) · 입력 · log 값."""
    if name == "경기인천오피스텔":
        t = pd.read_parquet(FEAT / "offi_rows.parquet").reset_index(drop=True)
        x = pd.read_parquet(FEAT / "offi_inputs.parquet").reset_index(drop=True)[[c for c in of.COLS]].copy()
        x["구c"] = pd.Categorical(t["구"])
        t["화면"], t["y"] = shown(t, pd.read_parquet(FEAT / "offi_past.parquet")), np.log(t["㎡당"])
        k = t.rename(columns={"건물": "집"}).assign(잴=t["거래유형"].eq("중개거래") & t["화면"], 배울=t["거래유형"].ne("직거래") & t["계약일"].ge(of.TRAIN_START), 꼴="오피스텔")
        return k, x
    key, x = table("2026-11-30", pd.read_parquet(SEOUL))
    x = pd.DataFrame(x, columns=CONFIG["features"])
    key = key.rename(columns={"단지일련번호": "집", "계약일자": "계약일"}).assign(y=np.log(key["거래금액"].astype(float)), 꼴="아파트", 배울=True)
    key["잴"] = key["거래유형"].eq("중개거래") & (key["시도"].eq("서울") if name == "서울아파트" else key["시도"].ne("서울"))
    if name == "서울아파트":
        q = key["시도"].eq("서울").to_numpy()
        key, x = key[q].reset_index(drop=True), x[q].reset_index(drop=True)
    return key, x


def run(name: str, seeds=(42, 101)) -> None:
    k, x = load(name)
    month = k["계약일"].dt.to_period("M")
    a = pd.read_parquet(OUT / "area.parquet")
    add = k[["집", "꼴"]].astype(str).assign(월=month.astype(str)).merge(a, on=["집", "꼴", "월"], how="left", validate="many_to_one")
    for c in SUB + SALE + ONE:
        x[c] = add[c].to_numpy(np.float32)
    base = list(of.COLS) if "오피스텔" in name else CONFIG["features"]
    par = dict(of.PARAMS) if "오피스텔" in name else {**CONFIG["params"], "categorical_feature": [base.index(c) for c in CONFIG["categorical"]]}
    par["n_jobs"] = 4
    print(name, x.shape, x[SUB + SALE + ONE].isna().mean().round(3).to_dict(), flush=True)
    for part, (lo, hi) in PICK.items():
        use = (k["배울"] & month.lt(pd.Period(lo) - 1)).to_numpy()
        ask = (k["잴"] & month.between(pd.Period(lo), pd.Period(hi))).to_numpy()
        for seed in seeds:
            for s, extra in SETS[name].items():
                path = OUT / f"{name}_{part}_{s}_{seed}.parquet"
                if path.exists():
                    continue
                t0 = time.time()
                fit = lgb.LGBMRegressor(**{**par, "random_state": seed}).fit(x.loc[use, base + extra], k.loc[use, "y"])
                p = pd.DataFrame({"row": np.flatnonzero(ask), "p": fit.predict(x.loc[ask, base + extra])})
                p.to_parquet(path)
                print(part, seed, s, f"{100 * (np.exp(p['p'].to_numpy() - k.loc[ask, 'y']) - 1).abs().mean():.3f}", f"{time.time() - t0:.0f}초", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    {"dong": dong, "build": build}[sys.argv[1]]() if sys.argv[1] in ("dong", "build") else run(sys.argv[2])
