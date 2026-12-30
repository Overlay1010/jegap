"""오피스텔 달별 예측(난수 0) → 잔차 · 80% 범위 (노트북 03가 쓴다). 서울은 서울 모델, 경기 · 인천은 '경기인천' 모델."""

import numpy as np
import pandas as pd
from apt_core import officetel as of
from apt_core.models import interval as iv
from offi_one_vs_region import OUT, table
from offi_tune import LONG, MONTHS

EVERY = LONG.append(MONTHS)


def residuals(seed: int = 0) -> pd.DataFrame:
    """2022-07 ~ 2026-11 중개거래의 r = log(실제 ÷ 예측), 서비스의 범위 구간(직전 · 흐름), 직전 거래가 이상하게 쌌는지."""
    t, f = table()
    k = pd.read_parquet(OUT / "key.parquet", columns=["㎡당"])
    assert np.allclose(k["㎡당"], t["㎡당"])
    odd = t.assign(이상=t["㎡당"] < 0.7 * f["직전3건중위㎡당"], 공개일=t["계약일"] + pd.Timedelta(30, "D"))[t["거래유형"].ne("직거래")]
    odd = odd.sort_values("계약일", kind="stable").drop_duplicates(["건물", "면적키", "공개일"], keep="last").sort_values("공개일")
    out = []
    for name in ("서울", "경기인천"):
        p = pd.concat([pd.read_parquet(OUT / f"{m}_{name}_{seed}.parquet") for m in EVERY]).set_index("row")["p"]
        o = t.loc[p.index].assign(r=np.log(t.loc[p.index, "㎡당"]) - p, 예상가=np.exp(p) * t.loc[p.index, "면적"], 월=lambda v: v["계약일"].dt.to_period("M"))
        o = o.assign(기준일=o["계약일"], 단지일련번호=o["건물"], 계약일자=o["계약일"], 직전경과일=f.loc[o.index, "직전경과일"])
        out.append(o.join(of.segment(o, f.loc[o.index], o)))
    d = pd.concat(out).sort_values("계약일", kind="stable").reset_index(drop=True)
    d = pd.merge_asof(d, odd[["건물", "면적키", "공개일", "이상"]], left_on="계약일", right_on="공개일", by=["건물", "면적키"])
    return d.assign(이상=d["이상"].eq(True), 비교=d["화면"] & d["직전경과일"].le(365), 모델=np.where(d["시도"].eq("서울"), "서울", "경기인천"))


def measure(x: pd.DataFrame) -> pd.DataFrame:
    return x.assign(
        포함=100 * x["r"].between(x["lo"], x["hi"]),
        폭=100 * (np.exp(x["hi"]) - np.exp(x["lo"])),
        위=100 * (x["r"] > x["hi"]),
        오차=100 * (np.exp(-x["r"]) - 1).abs(),
    )


def attach(d: pd.DataFrame, a: str, b: str, seg: list[str], least: int = 0) -> pd.DataFrame:
    """달마다 m-4 ~ m-2월 잔차의 8% · 92%. least보다 적은 칸은 서비스 구간(직전 × 흐름)의 값을 빌린다."""
    out = []
    for _, one in d.groupby("모델"):
        for m in pd.period_range(a, b, freq="M"):
            x = one[one["월"].eq(m)]
            band = iv.attach(x, *iv.table(one, m, of.SEGMENTS, of.ALPHA, of.WINDOW), of.SEGMENTS)
            if seg != of.SEGMENTS:
                w = one[one["월"].between(m - (of.WINDOW + 1), m - 2)]
                fine = iv.attach(x, *iv.table(one, m, seg, of.ALPHA, of.WINDOW), seg)
                n = w.groupby(seg).size().reindex(pd.MultiIndex.from_frame(x[seg])).fillna(0).to_numpy()
                band = band.where(pd.Series(n < max(least, 1), x.index), fine, axis=0)
            out.append(x.join(band))
    return measure(pd.concat(out))


def scaled(d: pd.DataFrame, a: str, b: str, pull: int = 100) -> pd.DataFrame:
    """시도 × 직전 × 흐름의 범위(30건 미만 칸은 직전 × 흐름)에 시군구 크기를 곱한다.
    크기 = 비교해 줄 집의 지난 12달(m-13 ~ m-2) 틀린 크기 평균 ÷ 그 시도 평균, 1 쪽으로 pull건만큼 당김."""
    d = d.assign(배=1.0, 크기=d["r"].abs())
    for m in pd.period_range(pd.Period(a) - (of.WINDOW + 2), b, freq="M"):
        w = d[d["월"].between(m - 13, m - 2) & d["비교"]]
        g = (w["크기"] / w.groupby("시도")["크기"].transform("mean")).groupby(w["구"]).agg(["sum", "size"])
        now = d["월"].eq(m)
        d.loc[now, "배"] = d.loc[now, "구"].map((g["sum"] + pull) / (g["size"] + pull)).fillna(1.0)
    x = attach(d.assign(r=d["r"] / d["배"]), a, b, ["시도", *of.SEGMENTS], 30)
    return measure(x.assign(**{c: x[c] * x["배"] for c in ("r", "lo", "hi")}))
