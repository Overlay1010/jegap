# 노트북 05: 학습 기간 안에서 범위 규칙 고르기 → o5_pick.csv
from o5_lib import *

x = rows(["o4_wf_2023-09_2025-06.parquet"])
out = []
for n, seg in SEGS.items():
    for w in WINDOWS:
        for a in ALPHAS:
            out.append({"방법": n, "창(월)": w, "α": a, **score(by_table(x, PICK, seg, w, a))[2]})
for a in ALPHAS:
    out.append({"방법": "오차 크기 모델", "창(월)": 3, "α": a, **score(by_model(x, PICK, a))[2]})
r = pd.DataFrame(out)
r["통과"] = (r["포함"] >= 82) & (r["최저"] >= 75)
r.round(2).to_csv(Path(__file__).parent / "o5_pick.csv", index=False)
print(r.sort_values(["통과", "폭"], ascending=[False, True]).round(2).to_string(index=False))
