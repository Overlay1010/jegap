"""새 모델의 80% 범위(방식은 노트북 05 그대로: 직전 × 흐름, 3개월, 8%)와, 더 줄일 수 있는 한계.
한계 = 같은 건물 · 면적의 앞뒤 90일 안 다른 중개거래 평균가로 맞힌 오차. 예측할 때는 모르는 값이라 비교용이다."""

from o5_lib import *

NOW = [f"o7_{p}.parquet" for p in ("2023-09_2024-08", "2024-09_2025-07", "2025-08_2026-06")]
NEW = [f"o9_wf_이력_lgb2021_{p}.parquet" for p in ("2023-09", "2025-07")]
shown = pd.read_parquet("o9_feat.parquet")["화면"]
out = []
for nm, files in (("지금", NOW), ("새 모델", NEW)):
    x = rows(files)
    for t, m in (("검증", VALID), ("시험", TEST)):
        y = by_table(x, m, ["직전", "흐름"], 3, 0.08)
        y["안"], y["폭"] = y["r"].between(y["lo"], y["hi"]) * 100, (np.exp(y["hi"]) - np.exp(y["lo"])) * 100
        s = shown.reindex(y.index)
        for k, v in (("비교해 줄 집", y[y["판정대상"]]), ("나머지 (화면에 있는 집)", y[~y["판정대상"] & s]), ("화면에 있는 집 전체", y[s])):
            out.append([t, k, nm, len(v), v["안"].mean(), v["폭"].mean()])
o = pd.DataFrame(out, columns=["기간", "집", "모델", "건수", "범위 안", "폭"]).round(1).sort_values(["기간", "집", "모델"])
o.to_csv(HERE5 / "o9_band.csv", index=False, encoding="utf-8-sig")
print(o.to_string(index=False))

x = x.join(shown)
a = load()
a = a[a["중개"]]
a["u"] = a["건물"].astype(str) + "|" + a["면적키"].astype(str)
x["u"] = x["건물"].astype(str) + "|" + x["면적키"].astype(str)
by = {k: (v["계약일"].to_numpy(), v["㎡당"].to_numpy(), v.index.to_numpy()) for k, v in a.groupby("u")}
x = x[(x["월"] >= "2025-07") & x["화면"]]


def other(r):
    d, p, i = by[r["u"]]
    k = (np.abs((d - np.datetime64(r["계약일"])) / np.timedelta64(1, "D")) <= 90) & (i != r.name)
    return p[k].mean() if k.any() else np.nan


x["남"] = x.apply(other, axis=1)
x["오차"], x["한계"] = 100 * np.abs(np.exp(-x["r"]) - 1), 100 * np.abs(x["남"] / x["㎡당"] - 1)
z = x[x["남"].notna()]
print(z.groupby("판정대상")[["오차", "한계"]].agg(["size", "mean", "median"]).round(2).to_string())
