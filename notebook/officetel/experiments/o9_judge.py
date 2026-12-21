"""채택 판정: python o9_judge.py <입력> <모델> → o9_judge.csv. 지금 모델 = 노트북 05 · 서비스의 달별 예측(o7_*)"""

from o9_run import *

name, model = sys.argv[1:]
d = data9()
new = pd.concat([pd.read_parquet(f) for f in sorted(Path(".").glob(f"o9_wf_{name}_{model}_*.parquet"))]).set_index("i")["p0"]
old = pd.concat([pd.read_parquet(f"o7_{p}.parquet") for p in ("2023-09_2024-08", "2024-09_2025-07", "2025-08_2026-06")]).set_index("i")["p0"]
x = d.loc[new.index]
x["old"], x["new"] = ape(x["㎡당"], np.exp(old.reindex(new.index))), ape(x["㎡당"], np.exp(new))
gap = x["직전경과일"]
x["집"] = np.where(~x["화면"], "(화면에 없던 집)", np.select([gap <= 365, gap <= 730, gap > 730], ["비교해 줄 집", "1~2년 전 거래", "2~5년 전 거래"], "직거래 · 최근 30일 거래뿐"))
g, r = np.random.default_rng(0), []


def line(nm, k, y):
    s = y.groupby(y["건물"].astype(str)).agg(o=("old", "sum"), n=("new", "sum"), c=("new", "size")).to_numpy(float)
    boot = [(lambda q: (q[1] - q[0]) / q[2])(s[g.integers(0, len(s), len(s))].sum(0)) for _ in range(2000)]
    lo, hi = np.quantile(boot, [0.025, 0.975])
    r.append([nm, k, len(y), y["old"].mean(), y["new"].mean(), y["new"].mean() - y["old"].mean(), lo, hi])


for nm, a, b in (("검증", "2025-07-01", "2025-12-31"), ("시험", "2026-01-01", "2026-06-30")):
    y = x[x["계약일"].between(a, b)]
    line(nm, "화면에 있는 집 전체", y[y["화면"]])
    line(nm, "나머지 (화면에 있는 집)", y[y["화면"] & (y["집"] != "비교해 줄 집")])
    for k, v in y.groupby("집"):
        line(nm, k, v)
t = pd.DataFrame(r, columns=["기간", "집", "건수", "지금", "새 모델", "차이", "95% 아래", "위"]).round(2)
t.to_csv(HERE8 / "o9_judge.csv", index=False, encoding="utf-8-sig")
print(t.to_string(index=False))
