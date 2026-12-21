"""나머지 중 거래 전에 이미 화면에 있던 집(같은 건물 · 같은 전용면적이 그 전 5년 안에 거래됨, 직거래 포함)과 없던 집을 나눠 오차와 80% 범위를 잰다."""

from o5_lib import *

x = rows([f"o7_{p}.parquet" for p in ("2023-09_2024-08", "2024-09_2025-07", "2025-08_2026-06")])
t = load()[["건물", "면적", "계약일"]].astype({"건물": str})
last = t.drop_duplicates().sort_values("계약일")
q = x[["건물", "면적", "계약일"]].astype({"건물": str}).reset_index().sort_values("계약일")
prev = pd.merge_asof(
    q, last.rename(columns={"계약일": "앞"}).assign(계약일=lambda d: d["앞"]), on="계약일", by=["건물", "면적"], allow_exact_matches=False
).set_index("index")["앞"]
x["화면"] = (x["계약일"] - prev.reindex(x.index)).dt.days <= 1826
x["오차"], gap = 100 * np.abs(np.exp(-x["r"]) - 1), x["직전경과일"]
x["칸"] = np.where(
    gap <= 365,
    "1 비교해 줄 집",
    np.where(
        x["화면"],
        np.select([gap <= 730, gap > 730], ["2 같은 면적 1~2년 전", "3 같은 면적 2~5년 전"], "4 최근 30일 거래 · 직거래뿐"),
        "5 화면에 없던 집 (그 면적 첫 거래)",
    ),
)
out = []
for nm, m in (("검증", VALID), ("시험", TEST)):
    y = by_table(x, m, ["직전", "흐름"], 3, 0.08)
    y["안"], y["폭"] = y["r"].between(y["lo"], y["hi"]) * 100, (np.exp(y["hi"]) - np.exp(y["lo"])) * 100
    for k, v in [
        *y.groupby("칸"),
        ("나머지 중 화면에 있는 집", y[(gap.reindex(y.index).gt(365) | gap.reindex(y.index).isna()) & y["화면"]]),
        ("화면에 있는 집 전체", y[y["화면"]]),
    ]:
        out.append([nm, k, len(v), v["오차"].mean(), v["오차"].median(), (v["오차"] > 20).mean() * 100, v["안"].mean(), v["폭"].mean(), v["묶음"].mean() * 100])
o = pd.DataFrame(out, columns=["기간", "집", "건수", "평균 오차", "가운데", "20% 넘음", "범위 안", "범위 폭", "일괄 매매%"]).round(1)
o.to_csv(HERE5 / "o8_shown.csv", index=False, encoding="utf-8-sig")
print(o.to_string(index=False))
y = x[x["칸"].str[0].eq("5") & (x["월"] >= "2025-07")]
print("화면에 없던 집: 3년 이하 새 건물 비율", round((y["연식"] <= 3).mean() * 100), "% · 오차", y.groupby(y["연식"] <= 3)["오차"].mean().round(1).to_dict())
