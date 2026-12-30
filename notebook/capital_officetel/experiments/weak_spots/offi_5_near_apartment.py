"""오피스텔: 근처 아파트 칸을 넣어 다시 배우기

근처 아파트 입력 시험 (경기 · 인천 오피스텔).
결과를 보기 전에 정한 규칙 (2026-12-30)
- 고르기: 2024상 · 2024하 · 2025상, 난수 0 · 1. 화면에 있는 집 전체 오차. 평균 0.05%p 이상 낮고 세 묶음 중 두 묶음 이상에서 낮은 후보 중 가장 낮은 하나만 확인으로
- 확인: 2025-07 ~ 2026-11 달마다 다시 배우기, 난수 0. 0.1%p 이상 낮고 건물 재추출 95% 구간이 0 아래, 비교 · 나머지 · 경기 · 인천 어느 쪽도 0.05%p 넘게 나빠지지 않으면 통과"""

import sys

sys.path.insert(0, "notebook/capital_officetel/experiments")

import lightgbm as lgb
import numpy as np
import pandas as pd
from offi_one_vs_region import FEAT, of, shown

OUT = "data/snapshots/capital/2026-12/model/weak_spots"
D = OUT
t = pd.read_parquet(FEAT / "offi_rows.parquet")
f = pd.read_parquet(FEAT / "offi_inputs.parquet").reset_index(drop=True)
t = t.reset_index(drop=True)
t["화면"] = shown(t, pd.read_parquet(FEAT / "offi_past.parquet"))
f["구c"] = pd.Categorical(t["구"])
x = pd.read_parquet(D + "/apt_in.parquet").reset_index(drop=True)
f = pd.concat([f, x], axis=1)
IDX = ["지수변화_직전뒤", "지수변화_13주", "지수변화_52주"]
APT = ["아파트㎡당", "아파트변화_직전뒤", "아파트변화_1년", "아파트거래수", "아파트대비직전"]
SETS = {"지금": [], "지수": IDX, "아파트": APT, "둘다": IDX + APT}
y = np.log(t["㎡당"])
mon = t["계약일"].dt.to_period("M")
ask = t["거래유형"].eq("중개거래") & t["화면"]
if __name__ == "__main__":
    R = []
    for lab, a, b in (("2024상", "2024-01", "2024-06"), ("2024하", "2024-07", "2024-12"), ("2025상", "2025-01", "2025-06")):
        use = of.training_rows(t, pd.Period(a, "M"))
        q = ask & mon.between(pd.Period(a, "M"), pd.Period(b, "M"))
        for seed in (0, 1):
            for k, add in SETS.items():
                m = lgb.LGBMRegressor(**{**of.PARAMS, "random_state": seed}).fit(f.loc[use, of.COLS + add], y[use])
                e = (np.exp(m.predict(f.loc[q, of.COLS + add]) - y[q]) - 1).abs() * 100
                comp = f.loc[q, "직전경과일"].le(365)
                R.append((lab, seed, k, e.mean(), e[comp].mean(), e[~comp].mean(), e[t.loc[q, "구"].str.startswith("인천")].mean()))
                print(R[-1], flush=True)
    r = pd.DataFrame(R, columns=["묶음", "난수", "입력", "전체", "비교", "나머지", "인천"])
    p = r.groupby(["입력", "묶음"])[["전체", "비교", "나머지", "인천"]].mean()
    print((p - p.loc["지금"]).round(3).to_string())
    print((r.groupby("입력")[["전체", "비교", "나머지", "인천"]].mean()).round(3).to_string())
