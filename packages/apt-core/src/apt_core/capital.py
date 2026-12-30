"""경기 · 인천 아파트의 모델 입력 201열 (노트북 capital_apartment/02 ~ 05 이식). 서울의 sources + merge에 해당한다.

- read(folder, root) → build(raw, months) → features(rows, src, columns)
- folder = 받은 경기 · 인천 자료 (backend collect.capital · capital_inputs가 쓰는 폴더 모양)
- root = 서울 수집 폴더: data/capital(거의 안 바뀌는 중간 표, 커밋) · 서울과 함께 쓰는 자료(금리 · 심리 · 직장인구 · 정책 이벤트 · 서울 학원)
- '서울' 이름이 붙은 입력 칸에는 그 집 시도(경기 · 인천)의 값을 넣는다. 모델이 배운 것과 같은 뜻이다
- 메모리: 전월세 270만 건이 가장 무겁다 → 맨 먼저 시도별로 읽고, 결과는 float32로 돌려준다 (서버 한도 4.5GiB, 2026-12-29 측정)
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from apt_core import guards
from apt_core.features import academy, last_trade, market, policy, rate, rent, school, supply
from apt_core.features import complex as cx
from apt_core.features import demographics as demo
from apt_core.features import location as loc
from apt_core.features import market_leading as ml

SIDO = {"28": "인천", "41": "경기"}
TRADES_FROM = "2021-07-01"  # 학습 행 (그 앞 거래는 직전 거래 · 시장 값에만)
TRADE_COLUMNS = ["sggCd", "umdCd", "umdNm", "bonbun", "bubun", "aptSeq", "aptNm", "dealYear", "dealMonth", "dealDay", "excluUseAr", "floor", "buildYear",
                 "dealAmount", "dealingGbn", "cdealType", "landLeaseholdGbn"]  # fmt: skip
RENT_COLUMNS = ["aptNm", "umdNm", "sggCd", "aptSeq", "dealYear", "dealMonth", "dealDay", "deposit", "monthlyRent", "excluUseAr"]
RONE = {"매매가격지수": "A_2024_00016", "전세가격지수": "A_2024_00019", "매매수급지수": "A_2024_00076", "전세수급지수": "A_2024_00077"}
WEEKLY = "T244183132827305"  # 부동산원 주간 매매지수
# 2026-07 인천 구 개편. 새 구는 옛 구의 통계를 이어 쓴다
OLD_GU = {"제물포구": "(구)중구", "영종구": "(구)중구", "서해구": "(구)서구", "검단구": "(구)서구"}
ZONE_NOW = {"중구": ["제물포구", "영종구"], "동구": ["제물포구"], "서구": ["서해구", "검단구"]}
_MID, _WEST = "중 · 동구", "서 · 검단구"  # 공급 통계는 나뉘기 전 묶음으로
BUNDLE = {g: _MID for g in ("제물포구", "영종구", "(구)중구", "중구", "동구")} | {g: _WEST for g in ("서해구", "검단구", "(구)서구", "서구")}
TOWN_HINT = {"갈현동": "과천시", "양근리": "양평군", "장항": "고양시", "안양동": "안양시"}  # 시군구 이름이 없는 분양공고 주소
ZONE_COLUMNS = ["자치구", "designation", "start_date", "end_date", "start_announce_date"]  # policy.zone_flags가 읽는 칸
CATEGORICAL = ["거래유형", "토지임대부아파트여부"]


# ---------------- 읽기 ----------------
def read(folder: Path, root: Path) -> dict:
    """root = 서울 sources.read와 같은 수집 폴더. 전월세는 크기 때문에 경로만 넘긴다 (build가 시도별로 읽는다)."""
    tables, external = root / "data" / "capital", root / "data" / "external"
    seoul_edu = pd.read_parquet(root / "data" / "v2_5year_seoul" / "processed" / "academy" / "store_education_2020_2026.parquet")
    parquet = lambda name: pd.read_parquet(tables / f"{name}.parquet")  # noqa: E731
    xl = lambda name: pd.read_excel(external / name, sheet_name=0, header=None)  # noqa: E731
    return {
        "trades": pd.read_parquet(folder / "merged" / "apt_trade.parquet", columns=TRADE_COLUMNS),
        "rent_path": folder / "merged" / "apt_rent.parquet",
        "weekly": pd.read_parquet(folder / "rone" / f"{WEEKLY}.parquet"),
        "rone": {name: pd.read_parquet(folder / "rone" / f"{code}.parquet") for name, code in RONE.items()},
        "kosis": {p.stem: _here(p) for p in sorted((folder / "kosis").glob("*.parquet"))},
        "announcements": pd.concat([pd.read_parquet(folder / "applyhome" / f"{s}.parquet").assign(시도=s) for s in SIDO.values()], ignore_index=True),
        "tables": {
            name: parquet(name)
            for name in ("gu", "complex", "price_lot", "price_band", "rebuild_zone", "stations", "entrances", "stores", "academy", "schools")
        }
        | {"supply_official": parquet("supply_official"), "unsold": parquet("unsold")},
        "seoul_academy": seoul_edu.astype({"기준월": str}),
        "permit_zones": pd.read_csv(tables / "permit_zones.csv", parse_dates=["announce_date", "start_date", "end_announce_date", "end_date"]),
        "base_rate": pd.read_csv(external / "한국은행_기준금리.csv"),
        "loan_rate": pd.read_csv(external / "mortgage_rent_loan_rate_monthly.csv"),
        "housing_csi": ml.clean_bok(xl("주택가격전망CSI와 미분양주택.xlsx"), "주택가격전망CSI"),
        "ccsi": ml.clean_bok(xl("소비자심리지수(CCSI).xlsx"), "CCSI"),
        "workplace": pd.read_csv(external / "workplace_population.csv", encoding="cp949", dtype={"행정동_코드": str, "기준_년분기_코드": str}),
        "admin_area": pd.read_csv(external / "서울시 상권분석서비스(영역-행정동).csv", encoding="cp949", dtype={"행정동_코드": str}),
        "events": policy.read_events(external / "housing_policy_events_v2.csv"),
        "seoul_zones": policy.read_zones(external / "policy_zone_status_by_gu_v2.csv"),
    }


def _here(path: Path) -> pd.DataFrame:
    """전국 통계표에서 경기 · 인천 줄만. 지역 번호 매기는 법이 표마다 다르다."""
    d = pd.read_parquet(path)
    if path.stem.startswith("DT_408"):
        return d[d["C1"].str.contains(r"\.0005|\.0010")].copy()
    return d[d["C1"].str[:2].isin(["23", "31"] if path.stem == "DT_1JU1501" else list(SIDO))].copy()


# ---------------- 거래 ----------------
def _number(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.astype("string").str.replace(",", ""), errors="coerce").astype(float)


def clean(raw: pd.DataFrame, gu: pd.DataFrame) -> pd.DataFrame:
    """국토부 매매 원본 → 서울(base.clean)과 같은 이름의 칸. 해제된 거래도 들어 있다 (해제여부 'O')."""
    names = dict(zip(gu["법정동코드"].str[:5], gu["이름"].str.split(" ", n=1).str[1], strict=True))
    if unknown := set(raw["sggCd"]) - set(names):
        raise ValueError(f"시군구 이름을 모르는 코드 {sorted(unknown)[:5]} — data/capital/gu.parquet 갱신 필요")
    day = pd.to_datetime(raw["dealYear"] + "-" + raw["dealMonth"] + "-" + raw["dealDay"])
    t = pd.DataFrame(
        {
            "시도": raw["sggCd"].str[:2].map(SIDO),
            "시군구명": raw["sggCd"].map(names),
            "법정동시군구코드": raw["sggCd"],
            "법정동": raw["umdNm"].str.strip(),
            "단지일련번호": raw["aptSeq"].astype(str),
            "단지명": raw["aptNm"],
            "lot": raw["sggCd"] + raw["umdCd"] + raw["bonbun"].str.zfill(4) + raw["bubun"].str.zfill(4),
            "계약일자": day,
            "거래월일자": day.dt.to_period("M").dt.to_timestamp(),
            "전용면적": _number(raw["excluUseAr"]),
            "층": _number(raw["floor"]),
            "건축년도": _number(raw["buildYear"]),
            "거래금액": _number(raw["dealAmount"]),
            "거래유형": raw["dealingGbn"],
            "해제여부": np.where(raw["cdealType"].eq("O").fillna(False), "O", ""),
            "토지임대부아파트여부": raw["landLeaseholdGbn"],
        }
    )
    t["평당가"] = t["거래금액"] / (t["전용면적"] / market.PYEONG)
    return t


# ---------------- 부동산원 지수 ----------------
def _paths(columns, sido: str, gu: str) -> list[str]:
    """부동산원 지역 이름: 자기 → 위 지역들 → 시도. 시군구 지수가 없으면 시도 하나."""
    hit = [p for p in columns if p.startswith(sido) and p.endswith(">" + gu.replace(" ", ">"))]
    parts = (hit[0] if hit else sido).split(">")
    return [">".join(parts[:k]) for k in range(len(parts), 0, -1)]


def weekly_index(raw: pd.DataFrame, areas: pd.DataFrame) -> pd.DataFrame:
    """(자치구, 주, 지수). 시군구 지수가 시작되기 전은 바로 위 지역 지수를 겹치는 첫 주의 비율로 맞춰 잇는다."""
    wide = raw.pivot(index="주", columns="경로", values="값").sort_index()
    out = []
    for sido, gu in zip(areas["시도"], areas["시군구명"], strict=True):
        first, *above = _paths(wide.columns, sido, gu)
        s = wide[first].copy()
        for up in (wide[p] for p in above):
            if s.notna().all():
                break
            both = s.notna() & up.notna()
            s = s.fillna(up * (s[both].iloc[0] / up[both].iloc[0] if both.any() else 1.0))
        out.append(pd.DataFrame({"자치구": gu, "주": s.index, "지수": s.to_numpy()}))
    return pd.concat(out, ignore_index=True)


def index_region(raw: pd.DataFrame, areas: pd.DataFrame) -> dict[str, str]:
    """자기 주간 지수가 없는 시군구 → 대신 쓴 시도 이름 (강화 · 연천 · 가평 · 양평군)."""
    columns = raw["경로"].unique()
    return {gu: sido for sido, gu in zip(areas["시도"], areas["시군구명"], strict=True) if len(_paths(columns, sido, gu)) == 1}


def _leading(raw: dict, areas: pd.DataFrame, months: pd.PeriodIndex) -> pd.DataFrame:
    """시장 선행 16개. 시군구 지수의 빈 달은 위 지역 값으로."""
    rone = {
        n: d.assign(기준월=pd.PeriodIndex(d["기준월"], freq="M")).pivot(index="기준월", columns="경로", values="값").sort_index()
        for n, d in raw["rone"].items()
    }
    mood = raw["housing_csi"].merge(raw["ccsi"], on="기준월", how="outer")
    every = pd.period_range("2020-12", max(rone["매매가격지수"].index.max(), mood["기준월"].max()), freq="M")
    made: dict[str, pd.DataFrame] = {}

    def one(path: str) -> pd.DataFrame:
        if path not in made:
            b = pd.DataFrame({"기준월": every, "자치구": path, "권역": ""})
            for c in ("매매가격지수", "전세가격지수"):
                s = rone[c][path].reindex(every)
                b[c], b[f"{c}_전월증감률"] = s.to_numpy(), (s / s.shift(1) - 1).to_numpy() * 100
            parts = path.split(">")
            near = next(p for k in range(len(parts), 0, -1) if (p := ">".join(parts[:k])) in rone["매매수급지수"].columns)
            for c in ("매매수급지수", "전세수급지수"):
                b[c] = rone[c][near].reindex(every).to_numpy()
            made[path] = ml.compute(b.merge(mood, on="기준월", how="left"), until=months.max()).set_index("기준월")[ml.COLUMNS]
        return made[path]

    rows = []
    for sido, gu in zip(areas["시도"], areas["시군구명"], strict=True):
        first, *above = _paths(rone["매매가격지수"].columns, sido, gu)
        f = one(first)
        for p in above:
            f = f.combine_first(one(p))
        rows.append(f.reindex(months).assign(자치구=gu, 기준월=months.astype(str)))
    return pd.concat(rows, ignore_index=True)


# ---------------- 인구 ----------------
def _kosis(raw: dict, sido: str, codes: dict) -> dict:
    """demographics.base_table이 읽는 모양으로: 시도 줄의 이름을 '서울'(시도 값 자리)로 바꾸고 그 시도의 줄만."""
    code, prefix, full = {"경기": ("41", ".0010", "경기도"), "인천": ("28", ".0005", "인천광역시")}[sido]
    out = {}
    for name, d in raw.items():
        if name.startswith("DT_408"):
            d = d[d["C1"].str.contains(re.escape(prefix))]
            d = d.assign(C1_NM=d["C1_NM"].replace({full: "서울"}))
        elif name != "DT_1JU1501":
            d = d[d["C1"].str.startswith(code)]
            d = d.assign(C1_NM=np.where(d["C1"].eq(code), "서울", d["C1"].map(codes)))
            d = d[d["C1_NM"].notna()]  # 출장소는 이름이 없어 빠진다
        out[name] = d
    where = out["DT_408_2006_S0065"]  # 시도 밖 매입 = 서울 + 그 밖
    out["DT_408_2006_S0065"] = where.assign(C2_NM=where["C2_NM"].replace({"관할 시도외 서울": "관할 시도외 기타"}))
    return out


def _people(raw: dict, gu: pd.DataFrame, areas: pd.DataFrame, months: pd.PeriodIndex) -> pd.DataFrame:
    # 인천 중 · 동 · 서 · 남구는 개편 뒤에도 같은 이름이 있을 수 있어 옛 코드에 (구)를 붙인다
    codes = {c[:5]: " ".join(n.split()[1:]) for c, n in zip(gu["법정동코드"], gu["이름"], strict=True)}
    codes = {c: f"(구){n}" if n in ("중구", "동구", "서구", "남구") else n for c, n in codes.items()}
    out = []
    for sido in SIDO.values():
        d = demo.compute(demo.base_table(_kosis(raw["kosis"], sido, codes)), pd.period_range("2021-01", months.max(), freq="M")).set_index(["자치구", "month"])
        d = d[~d.index.duplicated()]
        have = set(d.index.get_level_values(0))
        whole = d[["서울_순이동률_12m", "서울_외지인매입_비중_3m"]].groupby(level="month").first().reindex(months)
        for g in areas.loc[areas["시도"].eq(sido), "시군구명"]:
            chain = [g, OLD_GU[g]] if g in OLD_GU else [g, g.split()[0]] if " " in g else [g]  # 구가 있는 시: 시 단위로만 나오는 값은 시 값
            parts = [d.loc[n].reindex(months) for n in chain if n in have]
            f = parts[0]
            for p in parts[1:]:
                f = f.combine_first(p)
            if g in OLD_GU:  # 새 구는 1년 전 값이 없어 변화율을 못 구하고 옛 구 통계는 끝났다 → 옛 구의 마지막 값을 이어 쓴다 (2027-07부터는 필요 없음)
                f = f.ffill(limit=12)
            out.append(f.assign(**whole).assign(자치구=g, 기준월=months.astype(str)))
    return pd.concat(out, ignore_index=True)[["기준월", "자치구", *demo.COLUMNS]]


# ---------------- 공급 ----------------
def _unit(gu: str) -> str:
    """공급 통계를 모으는 단위: 경기는 시 · 군, 인천은 나뉘기 전 묶음."""
    return BUNDLE.get(gu, gu.split()[0])


def _town(sido: str, text: str, units: list[str]) -> str | None:
    """분양공고 주소 → 공급 단위."""
    if sido == "인천":
        hit = [u for g in re.findall(r"(\S+?[구군])(?=[\s,]|$)", text) if (u := BUNDLE.get(g, g)) in units]
        return hit[0] if hit else (_WEST if "검단" in text else _MID if "영종" in text else None)
    hit = [u for u in units if u in text] or [u for u in units if re.search(rf"(^|\s){u[:-1]}", text)] or [v for k, v in TOWN_HINT.items() if k in text]
    return hit[0] if hit else None


def _supply(raw: dict, areas: pd.DataFrame, months: pd.PeriodIndex) -> pd.DataFrame:
    a = raw["announcements"]
    units = {s: sorted({_unit(g) for g in areas.loc[areas["시도"].eq(s), "시군구명"]}) for s in SIDO.values()}
    names = {s: sorted({*u, "옹진군"}) if s == "인천" else u for s, u in units.items()}
    a = a.assign(
        자치구=[_town(s, f"{x} {n}", names[s]) for s, x, n in zip(a["시도"], a["HSSPLY_ADRES"], a["HOUSE_NM"], strict=True)],
        공고일=pd.to_datetime(a["RCRIT_PBLANC_DE"]),
        세대수=pd.to_numeric(a["TOT_SUPLY_HSHLDCO"], errors="coerce").fillna(0),
        공공=a["HOUSE_DTL_SECD"].eq("03") | a["HOUSE_SECD"].eq("10"),
        입주예정월=pd.PeriodIndex(a["MVN_PREARNGE_YM"].str[:4] + "-" + a["MVN_PREARNGE_YM"].str[4:6], freq="M"),
    )
    c = raw["kosis"]["DT_1JU1501"]
    c = c[c["C1"].str.match(r"^(23|31)\d{3}$") & c["ITM_NM"].eq("아파트") & ~c["C1_NM"].isin(["동부", "읍부", "면부"])]
    c = c.assign(구=c["C1_NM"].map(_unit), 해=c["PRD_DE"].astype(int), 호=pd.to_numeric(c["DT"], errors="coerce"))
    out = []
    for sido, us in units.items():
        stock = c[c["C1"].str.startswith({"경기": "31", "인천": "23"}[sido]) & c["구"].isin(us)].groupby(["구", "해"])["호"].sum()
        grid = pd.DataFrame([(str(m), u) for m in months for u in us], columns=["기준월", "자치구"])
        when = pd.PeriodIndex(grid["기준월"], freq="M")
        known = np.minimum(np.where(when.month >= demo.CENSUS_RELEASE_MONTH, when.year - 1, when.year - 2), stock.index.get_level_values("해").max())
        homes = grid.assign(아파트재고=[stock.get((u, y), np.nan) for u, y in zip(grid["자치구"], known, strict=True)])
        u = raw["tables"]["unsold"].query("시도 == @sido")
        u = u.assign(구=np.where(u["구"].eq("계"), "계", u["구"].map(_unit))).groupby(["ref_month", "구"], as_index=False)[["미분양", "준공후미분양"]].sum()
        o = raw["tables"]["supply_official"].query("시도 == @sido")
        o = o.assign(ref_month=pd.PeriodIndex(o["ref_month"], freq="M"))
        out.append(supply.compute(grid, o, u, a[a["시도"].eq(sido) & a["자치구"].notna()], homes).assign(시도=sido))
    s = pd.concat(out, ignore_index=True).rename(columns={"자치구": "묶음"})
    g = areas.rename(columns={"시군구명": "자치구"}).assign(묶음=areas["시군구명"].map(_unit))
    return g.merge(s, on=["시도", "묶음"], how="left")[["기준월", "자치구", *supply.COLUMNS, *supply.RATIO_COLUMNS]]


# ---------------- 규제지역 ----------------
def _excluded(dong: str, out: list) -> bool:
    head, _, ri = dong.partition(" ")
    return any(head == t and (r is None or ri in r) for t, r in out)


def permit_table(z: pd.DataFrame, gus: list[str]) -> pd.DataFrame:
    """지정 공고 표 → 지금 시군구 × 지정 구간. '뺀곳' = 공고에서 빠진 읍 · 면 · 동 [(이름, 리 집합 또는 None)]."""
    rows = []
    for r in z.itertuples():
        names = ZONE_NOW.get(r.시군구) or ([g for g in gus if g.startswith(r.시군구 + " ")] or [r.시군구])
        note, out = r.exclusions if isinstance(r.exclusions, str) else "", []
        if "동탄2" in note:  # 동탄2 신도시만 지정
            names, out = ["화성시 동탄구"], [("능동", None)]
        elif note.rstrip().endswith("제외"):
            for x in re.sub(r"\(.*?\)|제외", "", note).split(","):
                t, _, ri = x.strip().partition(" ")
                out.append((t, set(ri.split("·")) if ri else None))
        kind = {"토지거래허가구역": "토허구역_구전역", "분양가상한제": "분양가상한제_일부동"}.get(r.designation, r.designation)
        rows += [(g, kind, r.start_date, r.end_date, r.announce_date, r.end_announce_date, out) for g in names]
    return pd.DataFrame(rows, columns=["자치구", "designation", "start_date", "end_date", "start_announce_date", "end_announce_date", "뺀곳"])


def zone_changes(every: pd.DataFrame, zones: pd.DataFrame) -> pd.DataFrame:
    """지정 표(permit_table 모양) → 지정 · 해제 이벤트. zones = every 중 볼 기간의 줄. 같은 날 범위만 바뀐 곳은 새 지정도 해제도 아니다."""
    new = []
    for (kind, day), q in zones.groupby(["designation", "start_announce_date"]):
        was = every[every["designation"].eq(kind) & every["end_announce_date"].eq(day)]["자치구"]
        if more := sorted(set(q["자치구"]) - set(was)):
            new.append((day, q["start_date"].min(), kind, "강화", ";".join(more)))
    for (kind, day), q in zones.dropna(subset=["end_date"]).groupby(["designation", "end_announce_date"]):
        again = every[every["designation"].eq(kind) & every["start_announce_date"].eq(day)]["자치구"]
        if kind != "분양가상한제_일부동" and (gone := sorted(set(q["자치구"]) - set(again))):
            new.append((day, q["end_date"].min() + pd.Timedelta(1, unit="D"), kind, "완화", ";".join(gone)))
    return pd.DataFrame(new, columns=["announce_date", "effective_date", "policy_category", "direction", "target_gu"])


def permit(z: pd.DataFrame, dongs: pd.DataFrame, gus: list[str], seoul_zones: pd.DataFrame, events: pd.DataFrame) -> dict:
    """policy가 읽는 표 셋: zones(지정 구간) · areas((시군구, 동) → 지정 표의 지역 이름, 동마다 다른 곳만) · events(전국 대책 + 이 지역의 지정 · 해제)."""
    every = permit_table(z, gus)
    zones = every[every["end_date"].isna() | every["end_date"].ge(TRADES_FROM)].reset_index(drop=True)
    keep, areas = [(i, g) for i, g in enumerate(zones["자치구"])], {}
    for g, d in zip(dongs["시군구명"], dongs["법정동"], strict=True):
        mine = zones[zones["자치구"].eq(g)]
        free = mine["뺀곳"].map(lambda o, d=d: _excluded(d, o)).astype(bool)
        if free.any():
            areas[g, d] = f"{g}#{d}"
            keep += [(i, f"{g}#{d}") for i in mine.index[~free]]
    if both := set(seoul_zones["자치구"]) & set(gus):
        raise ValueError(f"서울과 이름이 같은 시군구 {both}")

    hot = zones[zones["designation"].isin(["조정대상지역", "투기과열지구"])]

    def regulated(day) -> str | float:
        on = hot[(hot["start_date"] <= day) & (hot["end_date"].isna() | (hot["end_date"] >= day))]["자치구"]
        return ";".join(g for g in gus if g in set(on)) or np.nan

    target = [
        "전체" if s in ("전국", "수도권") else regulated(a if pd.notna(a) else e) if s == "규제지역" else np.nan
        for s, a, e in zip(events["target_scope"], events["announce_date"], events["effective_date"], strict=True)
    ]
    n = zone_changes(every, zones)
    n = n.assign(
        event_id=[f"G{i:03d}" for i in range(len(n))],
        policy_group="지역지정",
        event_role="시행",
        policy_name="지정 표",
        intensity=np.where(n["policy_category"].str.startswith("토허"), 1, 3),
    )
    return {
        # 서울 표는 이곳에 없는 지정 종류의 칸을 만들려고 함께 넣는다
        "zones": pd.concat([zones.loc[[i for i, _ in keep]].assign(자치구=[g for _, g in keep])[ZONE_COLUMNS], seoul_zones[ZONE_COLUMNS]], ignore_index=True),
        "areas": areas,
        "events": pd.concat([events.drop(columns="end_date").assign(target_gu=target), n], ignore_index=True),
    }


# ---------------- 합치기 ----------------
def build(raw: dict, months: pd.PeriodIndex) -> dict:
    """months: 시군구 × 월 표를 만들 기준월 (질의 행의 기준월을 모두 덮어야 한다)."""
    until, t = months.max().to_timestamp(), raw["tables"]
    sale = clean(raw.pop("trades"), t["gu"][t["gu"]["있음"]])  # 원본은 여기서 놓아준다 (메모리)
    sale = sale[sale.pop("해제여부").ne("O")].sort_values("계약일자", kind="stable").reset_index(drop=True)
    areas = sale.loc[sale["계약일자"].ge(TRADES_FROM), ["시도", "시군구명"]].drop_duplicates().sort_values(["시도", "시군구명"]).reset_index(drop=True)
    gus = areas["시군구명"].tolist()
    s: dict = {"history": sale, "areas": areas, "rent": {}}

    # 무거운 계산(거래마다 세 달을 붙이는 대출 규제 표 · 전월세)을 다른 큰 표를 들기 전에 한다
    p = permit(raw["permit_zones"], sale[["시군구명", "법정동"]].drop_duplicates(), gus, raw["seoul_zones"], raw["events"])
    s["zones"], s["zone_areas"], s["events"] = p["zones"], p["areas"], p["events"]
    grid = pd.DataFrame([(str(m), g) for m in months for g in gus], columns=["기준월", "자치구"])
    region = policy.region_month(s["events"], grid, s["zones"], policy.reference_trades(sale))[["기준월", "자치구", *policy.REGION_FEATURES]]
    for code, sido in SIDO.items():
        d = pd.read_parquet(raw["rent_path"], columns=RENT_COLUMNS, filters=[("sggCd", ">=", code), ("sggCd", "<", str(int(code) + 1))])
        cleaned = rent.clean(d)
        del d
        s["rent"][sido] = rent.tables(*cleaned, sale.loc[sale["시도"].eq(sido), ["법정동시군구코드", "법정동", "거래월일자", "평당가"]], until=until)
        del cleaned

    day = sale["계약일자"].dt
    s["last_trade_ref"] = last_trade.build_reference(sale.assign(해제여부="", 계약년도=day.year, 계약월=day.month, 계약일=day.day))
    s["weekly_index"], s["index_region"] = weekly_index(raw["weekly"], areas), index_region(raw["weekly"], areas)
    s["market"] = pd.concat([market.compute(g, until=until) for _, g in sale.groupby("시도")], ignore_index=True)
    s["complex"] = t["complex"]
    s["price_lot"], s["price_band"], s["rebuild_zone"] = t["price_lot"], t["price_band"], t["rebuild_zone"]
    s["schools"] = t["schools"]
    # 경계 근처 단지는 서울 학원도 센다. 두 자료가 다 있는 분기만
    edu, seoul_edu = t["academy"], raw["seoul_academy"]
    edu = pd.concat([edu, seoul_edu[edu.columns]], ignore_index=True)
    s["store_edu"] = edu[edu["기준월"].isin(set(t["academy"]["기준월"]) & set(seoul_edu["기준월"]))].astype({"위도": float, "경도": float})
    s["academy_clusters"] = academy.clusters(s["store_edu"])
    s["location"] = (t["stations"], t["entrances"], t["stores"], loc.job_quarters(raw["workplace"], raw["admin_area"]))

    rates = rate.compute(rate.monthly_rates(raw["base_rate"], raw["loan_rate"]), until=until)
    rates["기준월"] = rates.pop("거래월일자").dt.to_period("M").astype(str)
    out = grid.merge(rates, on="기준월", how="left", validate="many_to_one").merge(region, on=["기준월", "자치구"], validate="one_to_one")
    for part in (_leading(raw, areas, months), _people(raw, t["gu"], areas, months), _supply(raw, areas, months)):
        out = out.merge(part, on=["기준월", "자치구"], how="left", validate="one_to_one")
    s["region"] = out
    return s


def query_rows(queries: pd.DataFrame, history: pd.DataFrame) -> pd.DataFrame:
    """queries: 단지일련번호 · 전용면적 · 층 · 기준일 → 가상 거래 행 (중개거래). 단지의 고정 속성은 가장 최근 거래의 것."""
    static = ["시도", "시군구명", "법정동시군구코드", "법정동", "단지명", "lot", "건축년도", "토지임대부아파트여부"]
    one = history.drop_duplicates("단지일련번호", keep="last")[["단지일련번호", *static]]
    q = queries[["단지일련번호", "전용면적", "층", "기준일"]].merge(one, on="단지일련번호", how="left", validate="many_to_one")
    if (miss := q["시도"].isna()).any():
        raise ValueError(f"이력에 없는 단지 {int(miss.sum())}건: {q.loc[miss, '단지일련번호'].unique()[:5].tolist()}")
    day = pd.to_datetime(q.pop("기준일")).dt.normalize().astype("datetime64[ns]")
    return q.assign(계약일자=day, 거래월일자=day.dt.to_period("M").dt.to_timestamp(), 거래유형="중개거래").set_axis(queries.index)


def features(rows: pd.DataFrame, src: dict, model_columns: list[str], required: list[str] | None = None) -> pd.DataFrame:
    """rows: src['history'](학습) 또는 query_rows(서빙) 형식. 반환: rows 인덱스 × model_columns, 숫자는 float32 (모델이 배운 정밀도)."""
    numbers = [c for c in model_columns if c not in CATEGORICAL]
    column, filled = {c: j for j, c in enumerate(numbers)}, set()
    out = np.empty((len(rows), len(numbers)), np.float32, order="F")  # 한 번만 잡고 칸마다 바로 채운다 (74만 행 × 199칸 = 0.55GiB)
    r = rows.reset_index(drop=True)
    day = pd.to_datetime(r["계약일자"])
    c = src["complex"].set_index("단지일련번호").reindex(r["단지일련번호"].astype(str))
    r["위도"], r["경도"] = c["위도"].to_numpy(float), c["경도"].to_numpy(float)

    def put(d: pd.DataFrame, columns: list[str], where: np.ndarray | None = None, at: np.ndarray | None = None) -> None:
        """where = 값이 있는 행 (나머지는 빈칸), at = d의 몇째 줄을 쓸지."""
        for name in columns:
            if name not in column:
                continue
            if name in filled:
                raise ValueError(f"두 모듈이 같은 열을 냄: {name}")
            filled.add(name)
            v = pd.to_numeric(d[name], errors="coerce").to_numpy(dtype=np.float32, na_value=np.nan)
            if at is not None:
                v = v[at]
            if where is None:
                out[:, column[name]] = v
            else:
                out[~where, column[name]] = np.nan
                out[where, column[name]] = v

    age = day.dt.year - r["건축년도"]
    month = day.dt.month
    basic = {
        "전용면적": r["전용면적"],
        "층": r["층"],
        "위도": r["위도"],
        "경도": r["경도"],
        "연식": age.where(age.between(0, 100)),
        "경과월": (day.dt.year - 2021) * 12 + month - 7,
        "월_sin": np.sin(2 * np.pi * month / 12),
        "월_cos": np.cos(2 * np.pi * month / 12),
    }
    put(pd.DataFrame(basic), list(basic))
    put(last_trade.compute(r, src["last_trade_ref"], src["weekly_index"]), last_trade.COLUMNS)
    expected = policy.expected_price(src["history"], query=r)
    put(expected, ["예상가격_단지만"])

    put(cx.official_features(r, src["price_lot"], src["price_band"]), cx.OFFICIAL_COLUMNS)
    put(c, cx.ATTR_COLUMNS + cx.MIX_COLUMNS)
    put(cx.stage_features(r, src["rebuild_zone"]), cx.STAGE_COLUMNS)
    put(src["market"], market.COLUMNS, at=_rows_of(r[["시군구명", "거래월일자"]], src["market"]))

    names = [n for n in rent.MODEL_COLUMNS if n in column]
    lease = pd.DataFrame(np.nan, index=r.index, columns=names)
    for sido, tables in src["rent"].items():
        m = r["시도"].eq(sido)
        if m.any():
            lease.loc[m, names] = rent.compute(r[m], *tables)[names].to_numpy(float)
    put(lease, names)

    has = (r["위도"].notna() & r["경도"].notna()).to_numpy()  # 좌표를 못 찾은 단지는 위치 · 학교 · 학원이 빈칸
    q = r.loc[has, ["위도", "경도", "계약일자"]]
    put(school.compute(q, src["schools"]), school.COLUMNS, has)
    put(academy.compute(q, src["store_edu"], src["academy_clusters"], box=academy.CAPITAL_BOX), academy.COLUMNS, has)
    put(loc.compute(q, *src["location"]), loc.COLUMNS, has)

    price = expected["예상가격_만원"].to_numpy(float)
    where = [src["zone_areas"].get(k, k[0]) for k in zip(r["시군구명"], r["법정동"], strict=True)]
    state = policy.policy_state(pd.DataFrame({"지역": where, "계약일자": day}), "지역", "계약일자", src["events"], src["zones"])
    rule = pd.DataFrame(
        {
            "투기과열지구_계약일": state["투기과열지구"],
            "조정대상지역_계약일": state["조정대상지역"],
            "토허_구전역_계약일": state["토허_구전역"],
            "양도세중과_계약일": state["양도세중과_적용"],
            "주담대_LTV_적용": state["LTV_무주택"],
            "고가주택_주담대금지_해당": (state["고가주택_주담대금지"].eq(1) & (price > 150000)).astype(int),
            "주담대_한도비율": policy.mortgage_limit(state, price) / price,
            "토허_동노출": 0,  # 일부 필지만 묶은 고시는 거래의 0.1%도 안 돼 넣지 않는다 (노트북 04)
            "토허_단지지정": state["토허_구전역"],
        }
    )
    put(rule, list(rule))
    keys = pd.DataFrame({"기준월": day.dt.strftime("%Y-%m"), "자치구": r["시군구명"]})
    put(src["region"], [n for n in src["region"] if n not in keys], at=_rows_of(keys, src["region"]))

    if missing := [n for n in numbers if n not in filled]:
        raise ValueError(f"모델 열을 만드는 모듈이 없음: {missing[:5]}")
    check_months(out, numbers, r["시도"], day)
    table = pd.DataFrame(out, columns=numbers, index=rows.index, copy=False)
    kinds = {"거래유형": r["거래유형"].where(r["거래유형"].isin(["중개거래", "직거래"]), None), "토지임대부아파트여부": r["토지임대부아파트여부"]}
    for j, name in enumerate(model_columns):
        if name in kinds:
            table.insert(j, name, kinds[name].to_numpy())
    if required is not None:
        guards.check_required(table, required)
    return table


def check_months(x: np.ndarray, names: list[str], sido: pd.Series, day: pd.Series) -> None:
    """어느 시도의 어느 달에 통째로 빈 입력이 있으면 멈춘다: 월 단위 자료가 덜 온 채 배우거나 예측하지 않게.
    2022-07부터 본다 (그 앞은 비교할 지난 값이 없어 원래 비는 입력이 있다). 100건이 안 되는 달은 우연히 다 빌 수 있어 건너뛴다."""
    late = day.ge("2022-07-01").to_numpy()
    hole = []
    for (s, m), at in pd.Series(np.flatnonzero(late)).groupby([sido.to_numpy()[late], day.dt.strftime("%Y-%m").to_numpy()[late]]):
        if len(at) >= 100 and (blank := np.isnan(x[at.to_numpy()]).all(0)).any():
            hole.append(f"{s} {m} {[names[j] for j in np.flatnonzero(blank)][:5]}")
    if hole:
        raise ValueError(f"통째로 빈 입력 {len(hole)}곳 (자료 갱신 확인): {hole[:4]}")


def _rows_of(keys: pd.DataFrame, table: pd.DataFrame) -> np.ndarray:
    """시군구 × 월 표에서 keys마다의 줄 번호. 표에 그 키가 없으면 실패 (빈칸으로 조용히 넘어가지 않게)."""
    on = list(keys.columns)
    at = keys.merge(table[on].assign(_at=np.arange(len(table))), on=on, how="left", validate="many_to_one")["_at"]
    if (miss := at.isna()).any():
        raise ValueError(f"표에 없는 키 {int(miss.sum())}건: {keys[miss.to_numpy()].drop_duplicates().head(3).to_dict('records')}")
    return at.to_numpy(int)
