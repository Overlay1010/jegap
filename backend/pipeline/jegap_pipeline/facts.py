"""화면에만 쓰는 단지 사실: 세대수 · 세대당 주차 · 공급면적 (web-design 7-2, 2026-12-16). 모델 입력이 아니다.

건축물대장에는 틀린 값이 섞여 있어(가양6단지 주차 4.13대/세대, K-apt 0.46) K-apt와 맞대고, 어긋나면 비운다 — 화면은 값이 없으면 칸을 숨긴다.
"""

from __future__ import annotations

from itertools import combinations
from pathlib import Path

import pandas as pd
from apt_core.features.complex import complexes_of

HOUSEHOLD_TOLERANCE = 0.10  # 두 자료의 세대수가 이보다 다르면 한쪽이 틀렸거나 다른 범위라 주차를 비운다
SAME_HOUSEHOLDS = 0.01  # 이웃 필지를 더한 세대수가 K-apt와 이 안으로 맞아야 같은 단지로 본다
NEAR_BUN = 10  # 이웃 필지로 볼 본번 차이
PARKING_GAP = 0.3  # 세대당 대수. 두 자료가 이보다 다르면 어느 쪽이 맞는지 몰라 비운다 (맞댄 2,016곳 중 7.5%)
PARKING_ALONE = (0.3, 1.5)  # 한 자료에만 있을 때 믿는 범위. 맞댄 곳에서 1.5대 이하는 3%, 넘으면 31%가 어긋났고, 0.3대 아래는 일부만 적힌 대장이 있다
SUPPLY_GAP = 0.03  # 공급 ÷ 전용 비율 차이 (85㎡에서 약 1평)
KAPT_RATIO = (1.05, 1.6)  # K-apt 관리비부과면적 ÷ 전용면적합이 공급 비율로 볼 만한 범위 (주차장까지 넣어 적은 단지는 2를 넘는다)
OUTER_WALL_YEAR = 2003  # 벽체가 적혀 있고 연면적과 맞는 단지 중 K-apt와도 90% 넘게 맞는 첫 준공 해 (2002년 57% → 2003년 91%, web-design 7-2)


def kapt_table(basic: pd.DataFrame, detail: pd.DataFrame) -> pd.DataFrame:
    """K-apt 기본 · 상세 → 지번(lot)마다 세대수 · 세대당 주차 · 공급 비율. 한 지번에 K-apt 단지가 여럿이면 뺀다."""
    b = basic.merge(detail[["kaptCode", "kaptdPcnt", "kaptdPcntu"]], on="kaptCode", how="left")
    num = lambda c: pd.to_numeric(b[c], errors="coerce")  # noqa: E731
    jibun = b["kaptAddr"].str.extract(r"\s(\d+)(?:-(\d+))?(?:\s|$)")
    cars, households = num("kaptdPcnt").fillna(0) + num("kaptdPcntu").fillna(0), num("hoCnt")  # kaptdaCnt는 2026-12에 다른 값으로 바뀌었다
    ratio = num("kaptMarea") / num("privArea").where(lambda s: s > 0)
    out = pd.DataFrame(
        {
            "lot": b["bjdCode"].astype(str) + jibun[0].str.zfill(4) + jibun[1].fillna("0").str.zfill(4),
            "households": households,
            "parking": (cars / households).where((cars > 0) & (households > 0)),
            "supply_ratio": ratio.where(ratio.between(*KAPT_RATIO)),
            "dongs": num("kaptDongCnt"),
        }
    )
    return out.dropna(subset=["lot"]).drop_duplicates("lot", keep=False).set_index("lot")


def households(cx: pd.DataFrame, title: pd.DataFrame, kapt: pd.DataFrame) -> pd.Series:
    """cx: 단지마다 lot · name · households(거래 지번의 대장 세대수). 반환: 단지 전체 세대수.

    단지가 여러 필지에 걸치면 거래 지번의 대장에는 일부 동만 있다 (상계주공4 98세대, 실제 2,136).
    가까운 필지 가운데 건물 이름 · 준공 시기가 같고 따로 거래되지 않는 것을 더해, 세대수(1%)와 동 수(±2)가 모두 K-apt와 맞을 때만 고친다.
    K-apt 값을 그대로 쓰지 않는 까닭: 오피스텔 호까지 세거나 1 · 2단지를 묶어 적은 곳이 섞여 있다 (web-design 7-2).
    """
    r = title.assign(
        units=pd.to_numeric(title["hhldCnt"], errors="coerce").fillna(0), year=pd.to_numeric(title["useAprDay"].astype(str).str[:4], errors="coerce")
    )
    r = r[r["units"] > 0].assign(
        lot=lambda d: (
            d["sigunguCd"].astype(str).str.zfill(5)
            + d["bjdongCd"].astype(str).str.zfill(5)
            + d["bun"].astype(str).str.zfill(4)
            + d["ji"].astype(str).str.zfill(4)
        ),
        bld=lambda d: d["bldNm"].fillna("").astype(str).str.replace(r"\s*\d+동$", "", regex=True).str.strip(),
    )
    lots = r.groupby("lot").agg(
        units=("units", "sum"), dongs=("units", "size"), year=("year", "min"), bld=("bld", "first"), names=("dongNm", lambda s: frozenset(s.astype(str)))
    )
    lots["bun"] = lots.index.str[10:14].astype(int)
    by_dong = dict(list(lots.groupby(lots.index.str[:10])))
    stem = cx["name"].astype(str).str.replace(r"\(.*?\)", "", regex=True)  # '상계주공3(고층)' · '상계주공3(저층)'은 한 단지
    traded = stem.groupby(cx["lot"]).agg(set).to_dict()
    whole = cx["households"].copy()
    for i, lot, own in zip(cx.index, cx["lot"], pd.to_numeric(cx["households"]).astype(float), strict=True):
        if lot not in lots.index or lot not in kapt.index or not own < kapt.at[lot, "households"] * (1 - SAME_HOUSEHOLDS):
            continue
        me, total = lots.loc[lot], kapt.at[lot, "households"]
        near = by_dong[lot[:10]].drop(lot)
        near = near[(near["bun"] - me["bun"]).abs().le(NEAR_BUN) & (near["year"] - me["year"]).abs().le(1) & near["bld"].eq(me["bld"])]
        near = near.loc[[traded.get(x, {stem[i]}) == {stem[i]} and not (n & me["names"]) for x, n in near["names"].items()]]
        fits = []
        for q in (q for n in range(1, min(len(near), 6) + 1) for q in combinations(near.index, n)):
            units, dongs = own + near.loc[list(q), "units"].sum(), me["dongs"] + near.loc[list(q), "dongs"].sum()
            if abs(units - total) <= total * SAME_HOUSEHOLDS and abs(dongs - kapt.at[lot, "dongs"]) <= 2:
                fits.append((abs(units - total), abs(dongs - kapt.at[lot, "dongs"]), units, q))
        if fits:
            *_, units, q = min(fits)
            whole[cx["lot"].isin([lot, *q])] = units  # 같은 단지의 다른 거래 이름도 함께
    return whole


def parking(cx: pd.DataFrame, kapt: pd.DataFrame) -> pd.Series:
    """cx: 단지마다 lot · households · register(대장 세대당 주차). 반환: 화면에 보여 줄 세대당 주차 (모르면 NaN)."""
    k = kapt.reindex(cx["lot"])
    register, own = pd.to_numeric(cx["register"]).astype(float), pd.to_numeric(cx["households"]).astype(float)
    theirs, other = pd.Series(k["households"].to_numpy(float), cx.index), pd.Series(k["parking"].to_numpy(float), cx.index)
    agreed = register.where((register - other).abs() <= PARKING_GAP)
    one = register.fillna(other).where(register.isna() | other.isna())
    shown = agreed.fillna(one.where(one.between(*PARKING_ALONE)))
    return shown.mask((theirs / own - 1).abs() > HOUSEHOLD_TOLERANCE).round(2)


def supply(units: pd.DataFrame, built: pd.Series, kapt: pd.DataFrame) -> pd.DataFrame:
    """units: 지번 × 평형의 대표 한 집(area_m2 전용 · supply_m2 공급 · units 세대 수 · wall 벽체가 적힘 ·
    floor_ratio 건물 연면적 ÷ 전용 합). 반환: 화면에 보여 줄 lot · pyeong · supply_m2."""
    u = units.dropna(subset=["supply_m2"])
    w = u.assign(s=u["supply_m2"] * u["units"], a=u["area_m2"] * u["units"], walled=u["wall"] * u["units"]).groupby("lot")[["s", "a", "walled", "units"]].sum()
    ours = w["s"] / w["a"]
    theirs = kapt["supply_ratio"].astype(float).reindex(ours.index).where(lambda s: s.between(*KAPT_RATIO))
    near = lambda other: (ours / other - 1).abs() <= SUPPLY_GAP  # noqa: E731
    floor = u.groupby("lot")["floor_ratio"].first().astype(float)
    ok = near(theirs) | (theirs.isna() & near(floor) & (w["walled"] / w["units"] > 0.5) & (built.reindex(ours.index) >= OUTER_WALL_YEAR))
    return u.loc[u["lot"].map(ok), ["lot", "pyeong", "supply_m2"]].reset_index(drop=True)


def read_kapt(root: Path) -> pd.DataFrame:
    """가장 최근에 받은 K-apt 기본 · 상세 (data/external/kapt)."""
    last = lambda kind: pd.read_parquet(sorted((root / "data/external/kapt").glob(f"kapt_{kind}_seoul_*.parquet"))[-1])  # noqa: E731
    return kapt_table(last("basic"), last("detail"))


def supply_rows(history: pd.DataFrame, kapt: pd.DataFrame, root: Path) -> pd.DataFrame:
    """받아 둔 공급면적 표(collect.register_area) → 단지 × 평형 (complex_id · pyeong · supply_m2)."""
    units = pd.read_csv(root / "data/external/supply_area_seoul.csv", dtype={"lot": str})
    cx = complexes_of(history)[["단지일련번호", "lot"]]
    cx["built"] = cx["단지일련번호"].map(history.groupby("단지일련번호")["건축년도"].first())
    shown = supply(units, cx.groupby("lot")["built"].min(), kapt)
    return cx.rename(columns={"단지일련번호": "complex_id"}).merge(shown, on="lot")[["complex_id", "pyeong", "supply_m2"]]
