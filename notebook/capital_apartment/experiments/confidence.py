"""많이 틀릴 집을 미리 가를 수 있나: 서울 · 경기 · 인천 아파트와 오피스텔을 같은 규칙으로 (노트북 13이 읽는다).

    python notebook/capital_apartment/experiments/confidence.py

결과를 보기 전에 정한 규칙 (2026-12-30)
- 대상: 지금 비교해 주는 집(참고용이 아닌 집)의 중개거래. 예상 가격은 달마다 다시 배우며 맞힌 기록(보정 뒤), 80% 범위는 서비스 함수 그대로
- 기간: 아파트 고르기 2026-01 ~ 06 · 확인 2026-07 ~ (서울 10월, 경기 · 인천 11월), 오피스텔 고르기 2023-12 ~ 2025-06 · 확인 2025-07 ~ 2026-11
  경기 · 인천 아파트와 오피스텔은 '기록' 방법의 확인 기간을 이미 한 번 봤다(weak_spots/apt_4 · offi_7). 처음 보는 것은 서울 아파트와 '폭' · '둘' 방법
- 예상 크기 후보
  폭   = 지금 보여 주는 80% 범위의 반폭 (새 계산이 없다)
  기록 = (그 단지의 지난 1년 틀린 크기 합 + 10 × 시도 평균) ÷ (건수 + 10) × 직전 거래 경과의 배수. 계약 30일이 지난 거래만, 한 건은 30%까지만 센다
  둘   = 폭과 기록을 각각 고르기 평균으로 나눠 곱한 값의 제곱근
- 세 단계: 고르기 기간의 예상 크기 50% · 90% 자리에서 나눈다 (앞 절반 / 가운데 40% / 뒤 10%). 유형 · 모델(서울, 경기 · 인천)마다 따로
- 방법 고르기: 고르기 기간에서 뒤 단계와 앞 단계의 평균 오차 차이(여섯 곳 평균)가 가장 큰 것. 단 '폭'보다 0.3%p 넘게 크지 않으면 '폭'
- 통과: 확인 기간에 ① 여섯 곳(시도 × 유형) 모두 단계 사이 평균 오차가 1%p 이상씩 벌어지고
  ② 달마다 봐도 앞 단계가 뒤 단계보다 덜 틀리는 달이 90% 이상이고 (한 단계에 20건 이상인 달만)
  ③ 같은 집(단지 × 면적)이 20 ~ 60일 뒤에 다른 단계로 바뀌는 비율이 20% 이하
- 뒤 단계를 참고용으로 돌릴지: 두 기간 모두 뒤 단계의 평균 오차가 그곳의 지금 참고용 집(최근 1년 거래 없음)의 평균 오차 이상일 때만

범위를 기록에 맞추기 (위 결과에서 지금 범위의 포함률이 앞 단계 86 ~ 93%, 뒤 단계 70 ~ 80%인 것을 본 뒤 만든 안. 기준은 이 안의 결과를 보기 전에 정했다)
- 비교해 주는 집만: 지난 석 달 잔차를 그 집의 '기록'으로 나눠 범위표를 만들고(구간 · 8%는 지금과 같고 30건 미만 칸은 넓은 칸), 물어본 집의 기록을 다시 곱한다.
  '갈리는 단지' 배수와 오피스텔 시군구 크기는 쓰지 않는다(기록이 대신한다)
- 통과: 두 기간 · 여섯 곳 모두 ① 세 단계 포함률의 가장 큰 차이가 지금의 절반 이하이고 가장 낮은 단계가 78% 이상
  ② 전체 80% 이상 ③ 평균 폭이 0.3%p 넘게 넓어지지 않음 ④ 80% 미만 시군구(아파트 300건, 오피스텔 100건 이상)가 늘지 않음
- 확인 기간은 이미 본 자료라, 통과해도 새 거래로 다시 확인해야 한다
- 결과(2026-12-30): 통과 못 함. 다음 판정은 식을 바꾸지 않고 2026-12 ~ 2027-02월 거래로 한다: 오피스텔은 위 식 그대로(세 시도를 합쳐서),
  아파트는 '기록'의 제곱근으로 나누고 곱한다
"""

import json
import sys

import numpy as np
import pandas as pd

sys.path[:0] = ["notebook/capital_apartment/experiments", "notebook/capital_officetel/experiments"]
import offi_range  # noqa: E402
import range_rows as rr  # noqa: E402
from apt_core import capital_officetel as cof  # noqa: E402
from apt_core import merge  # noqa: E402
from apt_core import officetel as of  # noqa: E402
from apt_core.models import interval as iv  # noqa: E402
from apt_core.models import recent  # noqa: E402
from apt_core.models.grade import reference_reason  # noqa: E402
from jegap_pipeline import capital  # noqa: E402
from jegap_pipeline.collect import ROOT  # noqa: E402

OUT = rr.RUN / "confidence"
CFG = rr.CFG
SEG = {"아파트": ["단지", "가격대", "흐름"], "오피스텔": ["시도", *of.SEGMENTS]}
WIDE = {"아파트": capital.WIDE_SEGMENTS, "오피스텔": of.SEGMENTS}
KEEP = ["모델", "유형", "시도", "구", "단지번호", "면적", "계약일", "월", "r", "경과일", "비교", "lo", "hi"]
PERIODS = {
    "아파트": {"고르기": ("2026-01", "2026-06"), "확인": ("2026-07", "2026-11")},
    "오피스텔": {"고르기": ("2023-12", "2025-06"), "확인": ("2025-07", "2026-11")},
}
WAYS = ("폭", "기록", "둘")
CAP, PULL, LAG, YEAR = 30, 10, 30, 395


def seoul_apartments() -> pd.DataFrame:
    """r12_interval과 같은 방법으로 보정한 잔차 + 서비스의 범위."""
    t = pd.read_parquet(
        ROOT / "data/v2_5year_seoul/processed/v2_trade.parquet", columns=["transaction_id", "단지일련번호", "전용면적", "계약일자", "직전거래_경과일"]
    )
    o = pd.read_parquet(ROOT / "models/regression/v2/oof_predictions.parquet").merge(t, on="transaction_id", validate="one_to_one")
    v = pd.read_parquet(ROOT / "work/models/oof_served.parquet")
    assert not set(o["월"].astype(str)) & set(v["월"].astype(str))  # transaction_id는 판마다 새로 매기는 줄 번호라 달로 확인한다
    d = pd.concat([o, v], ignore_index=True)
    d["월"], d["계약일자"], d["단지일련번호"] = pd.PeriodIndex(d["월"].astype(str), freq="M"), pd.to_datetime(d["계약일자"]), d["단지일련번호"].astype(str)
    d["면적"] = d["전용면적"].round()  # 서비스가 같은 면적으로 묶는 단위
    d = d.sort_values("계약일자", kind="stable").reset_index(drop=True)
    # 2026-07부터의 표에는 직전 경과일이 없어 거래에서 센다 (직거래를 뺀 같은 단지 · 면적, 계약 30일이 지난 것)
    past = d[d["거래유형"].ne("직거래")][["단지일련번호", "면적", "계약일자"]].assign(
        직전=lambda x: x["계약일자"], 알수있는날=lambda x: x["계약일자"] + pd.Timedelta(LAG, "D")
    )
    m = pd.merge_asof(d, past.drop(columns="계약일자"), left_on="계약일자", right_on="알수있는날", by=["단지일련번호", "면적"])
    counted = (d["계약일자"] - m["직전"].to_numpy()).dt.days
    both = d["직전거래_경과일"].notna() & counted.notna() & d["계약일자"].ge("2025-01-01")
    assert (d["직전거래_경과일"] == counted)[both].all(), "직전 경과일이 표와 다름"
    d["경과일"] = d["직전거래_경과일"].where(d["월"] <= "2026-06", counted)
    d["흐름"] = iv.flow_band(iv.recent_residual(d.assign(기준일=d["계약일자"]), d[d["거래유형"].ne("직거래")])["단지_최근잔차"])
    d = d[d["거래유형"].eq("중개거래") & d["월"].ge("2024-07")].reset_index(drop=True)
    d["기준일"] = merge.serving_date(d["계약일자"]).to_numpy()
    d["공개일"] = recent.published_day(d, CFG["recent"]["published_share"])
    c = recent.correction(d, d, CFG["recent"])
    d["r"], d["가격대"] = d["r"] - c, iv.price_band(d["p"] + c, CFG["interval"]["price_band_억"])
    seg, out = CFG["interval"]["segments"], []
    for m in pd.period_range(PERIODS["아파트"]["고르기"][0], d["월"].max(), freq="M"):
        x = d[d["월"].eq(m)]
        out.append(x.join(iv.attach(x, *iv.table(d, m, seg, CFG["interval"]["alpha"], CFG["interval"]["window_months"]), seg)))
    band = pd.concat(out)[["lo", "hi"]]
    d = d.join(band)
    return d.assign(
        모델="서울",
        유형="아파트",
        시도="서울",
        구=d["단지일련번호"].str[:5],
        단지번호=d["단지일련번호"],
        계약일=d["계약일자"],
        비교=reference_reason(d["단지"], d["경과일"]) == "",
    )[[*KEEP, "단지", "가격대", "흐름"]]


def capital_apartments() -> pd.DataFrame:
    d = rr.residuals(42)
    d["가격대"] = iv.price_band(d["적정가"], [1.5, 3, 6, 9, 15])
    out = []
    for m in pd.period_range(PERIODS["아파트"]["고르기"][0], "2026-11", freq="M"):
        x, w = d[d["월"].eq(m)], d[d["월"].between(m - 13, m - 2)]
        out.append(capital.bands(m.to_timestamp(), x, x["단지일련번호"], w, CFG))
    d = d.join(pd.concat(out))
    return d.assign(
        모델="경기인천",
        유형="아파트",
        구=d["시군구명"],
        단지번호=d["단지일련번호"],
        면적=d["전용면적"].round(),
        계약일=d["계약일자"],
        경과일=d["직전거래_경과일"],
        비교=d["판정"],
    )[[*KEEP, "단지", "가격대", "흐름"]]


def officetels() -> pd.DataFrame:
    d = offi_range.residuals(0)
    names = pd.read_parquet(offi_range.OUT.parents[1] / "features/offi_rows.parquet", columns=["건물", "offiNm"])
    d["통째"] = d["건물"].isin(names.loc[names["offiNm"].str.contains("명지럭스타워"), "건물"])
    out = []
    for name, one in d.groupby("모델"):
        band = (of if name == "서울" else cof).scaled_band
        for m in pd.period_range(PERIODS["오피스텔"]["고르기"][0], "2026-11", freq="M"):
            x = one[one["월"].eq(m)]
            out.append(band(x, x, x[of.SEGMENTS], one, m))
    d = d.join(pd.concat(out))
    d = d[d["화면"] & ~d["통째"]]
    return d.assign(유형="오피스텔", 단지번호=d["건물"], 면적=d["면적키"], 경과일=d["직전경과일"], 비교=d["비교"] & ~d["이상"])[[*KEEP, *of.SEGMENTS]]


def past_miss(x: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """그 단지의 [30, 395일 전] 중개거래의 틀린 크기 합과 건수. x는 계약일 순."""
    day, cap = (x["계약일"] - pd.Timestamp("2020-01-01")).dt.days.to_numpy(), x["오차"].clip(upper=CAP).to_numpy()
    s, n = np.zeros(len(x)), np.zeros(len(x))
    for ix in x.groupby("단지번호").indices.values():
        c, at = np.r_[0, np.cumsum(cap[ix])], day[ix]
        hi, lo = np.searchsorted(at, at - LAG, "right"), np.searchsorted(at, at - YEAR, "left")
        s[ix], n[ix] = c[hi] - c[lo], hi - lo
    return s, n


def score(x: pd.DataFrame) -> pd.DataFrame:
    """한 모델(서울 또는 경기인천) × 한 유형. 세 방법의 예상 크기와 단계."""
    x = x.sort_values("계약일", kind="stable").reset_index(drop=True)
    x["오차"] = 100 * (np.exp(-x["r"]) - 1).abs()
    x["기간"] = np.select([x["월"].between(*map(pd.Period, v)) for v in PERIODS[x["유형"].iat[0]].values()], ["고르기", "확인"], "")
    s, x["지난건수"] = past_miss(x)
    pick = x["기간"].eq("고르기") & x["비교"]
    gone = pd.cut(x["경과일"].fillna(9999), [-1, 90, 180, 365, 1e5], labels=False)
    ratio = x[pick].groupby(gone[pick])["오차"].mean() / x.loc[pick, "오차"].mean()
    x["폭"] = 50 * (np.exp(x["hi"]) - np.exp(x["lo"]))
    x["기록"] = (s + PULL * x["시도"].map(x[pick].groupby("시도")["오차"].mean())) / (x["지난건수"] + PULL) * gone.map(ratio)
    x["둘"] = np.sqrt(x["폭"] / x.loc[pick, "폭"].mean() * x["기록"] / x.loc[pick, "기록"].mean())
    for w in WAYS:
        x[f"{w}_단계"] = np.where(x["비교"] & x["기간"].ne(""), np.digitize(x[w], x.loc[pick, w].quantile([0.5, 0.9])) + 1, 0)
    return x


def fitted(x: pd.DataFrame) -> pd.DataFrame:
    """score()한 한 묶음 → 기록에 맞춘 범위 lo2 · hi2 (비교해 주는 집)."""
    kind, out = x["유형"].iat[0], []
    x = x[x["비교"]]
    for m in sorted(x.loc[x["기간"].ne(""), "월"].unique()):
        now, w = x[x["월"].eq(m)], x[x["월"].between(m - (CFG["interval"]["window_months"] + 1), m - 2)]
        b = iv.attach_filled(now, w.assign(r=w["r"] / w["기록"]), SEG[kind], WIDE[kind], of.ALPHA, 30)
        out.append(b.mul(now["기록"], axis=0))
    return pd.concat(out).set_axis(["lo2", "hi2"], axis=1)


def judge_range(d: pd.DataFrame) -> pd.DataFrame:
    x = d[d["비교"] & d["기간"].ne("")]
    x = x.assign(**{f"포함{k}": 100 * x["r"].between(x[f"lo{k}"], x[f"hi{k}"]) for k in ("", "2")})
    x = x.assign(**{f"너비{k}": 100 * (np.exp(x[f"hi{k}"]) - np.exp(x[f"lo{k}"])) for k in ("", "2")})
    rows = []
    for (kind, sido, period), g in x.groupby(["유형", "시도", "기간"]):
        row = {"유형": kind, "시도": sido, "기간": period}
        for k, name in (("", "지금"), ("2", "맞춤")):
            t, gu = g.groupby("기록_단계")[f"포함{k}"].mean(), g.groupby("구")[f"포함{k}"].agg(["size", "mean"])
            row |= {f"{name} {a}": v for a, v in zip(("앞", "가운데", "뒤"), t, strict=True)}
            row |= {f"{name} 차이": t.max() - t.min(), f"{name} 전체": g[f"포함{k}"].mean(), f"{name} 폭": g[f"너비{k}"].mean()}
            row[f"{name} 80% 미만 구"] = int((gu["size"].ge(300 if kind == "아파트" else 100) & gu["mean"].lt(80)).sum())
        row["①"] = row["맞춤 차이"] <= row["지금 차이"] / 2 and min(row[f"맞춤 {a}"] for a in ("앞", "가운데", "뒤")) >= 78
        row["②"], row["③"] = row["맞춤 전체"] >= 80, row["맞춤 폭"] - row["지금 폭"] <= 0.3
        row["④"] = row["맞춤 80% 미만 구"] <= row["지금 80% 미만 구"]
        rows.append(row)
    return pd.DataFrame(rows)


def judge(d: pd.DataFrame) -> dict:
    x = d[d["비교"] & d["기간"].ne("")]
    place = ["유형", "시도"]
    gap = {w: (t := x[x["기간"].eq("고르기")].groupby([*place, f"{w}_단계"])["오차"].mean().unstack())[3].sub(t[1]).mean() for w in WAYS}
    best = max(gap, key=gap.get)
    way = best if gap[best] - gap["폭"] > 0.3 else "폭"
    res = {"고르기 차이": gap, "고른 방법": way}
    for w in WAYS:
        c, k = x[x["기간"].eq("확인")], f"{w}_단계"
        mean = c.groupby([*place, k])["오차"].mean().unstack()
        by = c.groupby([*place, "월", k])["오차"].agg(["size", "mean"]).unstack()
        full = (by["size"][[1, 3]] >= 20).all(axis=1)
        good = (by["mean"][1] < by["mean"][3])[full]
        y = c.sort_values("계약일")
        g = y.groupby(["유형", "모델", "단지번호", "면적"])
        days, change = g["계약일"].diff().dt.days, g[k].diff().ne(0)
        near = days.between(20, 60)
        res[w] = {
            "가장 좁은 차이": float(np.minimum(mean[2] - mean[1], mean[3] - mean[2]).min()),
            "앞이 나은 달": float(good.mean()),
            "잰 달": int(full.sum()),
            "단계가 바뀜": float(change[near].mean()),
        }
        res[w]["통과"] = res[w]["가장 좁은 차이"] >= 1 and res[w]["앞이 나은 달"] >= 0.9 and res[w]["단계가 바뀜"] <= 0.2
    return res


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    rows = pd.concat([seoul_apartments(), capital_apartments(), officetels()], ignore_index=True)
    parts = [score(x) for _, x in rows.groupby(["유형", "모델"])]
    d = pd.concat([x.join(fitted(x)) for x in parts], ignore_index=True)
    d.assign(월=d["월"].astype(str), 단지번호=d["단지번호"].astype(str)).to_parquet(OUT / "rows.parquet")
    res = judge(d)
    judge_range(d).to_csv(OUT / "range.csv", index=False, encoding="utf-8-sig")
    (OUT / "result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=1, default=float))
    print(judge_range(d).round(1).T.to_string())
