"""잎 288개 모델을 서비스에 넣기 전 확인: 서비스 코드가 만든 달별 잔차 두 벌(잎 72 · 288)로 오차와 80% 범위를 견준다 (노트북 14).

    python notebook/capital_apartment/experiments/leaves_range.py        # 잎 288의 표가 아직 없으면 지금 값만

결과를 보기 전에 정한 규칙 (2026-12-30)
- 대상: 경기 · 인천 중개거래 전체, 최근 거래 보정 뒤. 범위는 서비스 함수(capital.bands) 그대로, 달마다 그달에 쓸 수 있던 잔차로만 만든다
- 기간: 2026-01 ~ 06, 2026-07 ~ 10 (잔차 표가 있는 마지막 확정 달까지)
- 통과(모두 만족해야 넣는다)
  ① 오차: 기간 × 시도 네 칸 모두 지금보다 높지 않다
  ② 포함률: 네 칸 모두 80% 이상이고, 지금보다 1%p 넘게 떨어지지 않는다
  ③ 평균 폭: 두 기간 모두 지금보다 0.1%p 넘게 넓어지지 않는다
  ④ 시군구(두 기간 합쳐 300건 이상): 80% 미만인 곳이 지금보다 2곳 넘게 늘지 않고, 75% 미만인 곳이 새로 생기지 않는다
"""

import sys

import numpy as np
import pandas as pd
from apt_core import merge
from apt_core.models import interval as iv
from apt_core.models import recent
from jegap_pipeline import capital, predict
from jegap_pipeline.collect import ROOT

OUT = ROOT / "data/snapshots/capital/2026-12/model/leaves"
PERIODS = {"2026-01 ~ 06": ("2026-01", "2026-06"), "2026-07 ~ 10": ("2026-07", "2026-10")}


def rows(path, last: str = "2026-10") -> pd.DataFrame:
    cfg = capital.config()
    o = predict.oof_reference(pd.read_parquet(path))
    d = o[o["거래유형"].eq("중개거래")].reset_index(drop=True)
    d["기준일"] = merge.serving_date(d["계약일자"]).to_numpy()
    d["공개일"] = recent.published_day(d, cfg["recent"]["published_share"])
    c = recent.correction(d, d, cfg["recent"])
    d["r"], d["가격대"] = d["r"] - c, iv.price_band(d["p"] + c, capital.EDGES)
    out = []
    for m in pd.period_range("2026-01", last, freq="M"):
        x, w = d[d["월"].eq(m)], d[d["월"].between(m - 13, m - 2)]
        out.append(x.join(capital.bands(m.to_timestamp(), x, x["단지일련번호"], w, cfg)))
    d = pd.concat(out)
    d["오차"], d["포함"] = 100 * np.expm1(-d["r"]).abs(), 100.0 * d["r"].between(d["lo"], d["hi"])
    d["폭"] = 100 * (np.exp(d["hi"]) - np.exp(d["lo"]))
    return d.assign(시군구=d["단지일련번호"].str[:5], 기간=np.where(d["월"] <= "2026-06", *PERIODS))


def main() -> None:
    d = {n: rows(OUT / f"oof_{n}.parquet") for n in (72, 288) if (OUT / f"oof_{n}.parquet").exists()}
    cols = ["오차", "포함", "폭"]
    area = {n: x.groupby(["기간", "시도"])[cols].mean() for n, x in d.items()}
    time = {n: x.groupby("기간")[cols].mean() for n, x in d.items()}
    gu = {n: x.groupby("시군구")["포함"].agg(["mean", "size"]).query("size >= 300")["mean"] for n, x in d.items()}
    price = {n: x.groupby("가격대", observed=True)[cols].mean() for n, x in d.items()}
    for name, t in (("기간 × 시도", area), ("기간", time), ("가격대", price)):
        print(f"\n[{name}]\n{pd.concat(t, axis=1).round(3).to_string()}")
    for n, g in gu.items():
        print(f"잎 {n}: 시군구 {len(g)}곳 · 80% 미만 {(g < 80).sum()}곳 · 75% 미만 {(g < 75).sum()}곳 · 가장 낮은 곳 {g.min():.1f}%")
    print("2026-05 ~ 10:", {n: x[x["월"] >= "2026-05"].groupby("시도")[cols].mean().round(2).to_dict("index") for n, x in d.items()})
    if len(d) < 2:
        return
    a, b = d[72], d[288]
    same = len(a) == len(b) and (a["단지일련번호"].to_numpy() == b["단지일련번호"].to_numpy()).all() and (a["y"].to_numpy() == b["y"].to_numpy()).all()
    if not same:
        sys.exit("두 표의 거래가 다르다")
    diff, low = area[288] - area[72], [(g < 75) for g in gu.values()]
    checks = {
        "① 오차": (diff["오차"] <= 0).all(),
        "② 포함률": (area[288]["포함"] >= 80).all() and (diff["포함"] >= -1).all(),
        "③ 폭": (time[288]["폭"] - time[72]["폭"] <= 0.1).all(),
        "④ 시군구": (gu[288] < 80).sum() <= (gu[72] < 80).sum() + 2 and not (low[1] & ~low[0]).any(),
    }
    print("\n" + " · ".join(f"{k} {'통과' if v else '못 함'}" for k, v in checks.items()), "→", "넣는다" if all(checks.values()) else "넣지 않는다")


if __name__ == "__main__":
    main()
