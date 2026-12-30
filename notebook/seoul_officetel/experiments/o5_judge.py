# 노트북 05: 고른 규칙(직전 × 흐름 · 3개월 · 8%) 확인. python o5_judge.py 검증 | 시험 → o5_<구간>.csv
from o5_lib import *

RULE = (SEGS["직전 × 흐름"], 3, 0.08)
part = sys.argv[1]
files = ["o4_wf_2023-09_2025-06.parquet", "o4_fin_2025-07_2025-12.parquet"] + (["o4_fin_2026-01_2026-06.parquet"] if part == "시험" else [])
months = {"검증": VALID, "시험": TEST}[part]
x = rows(files)
y = by_table(x, months, *RULE)
y, seg, s = score(y)
print(part, len(y), {k: round(v, 2) if isinstance(v, float) else v for k, v in s.items()})

k = y[y["판정대상"]].groupby("건물")["포함"].agg(["sum", "size"]).to_numpy()
i = np.random.default_rng(0).integers(0, len(k), (2000, len(k)))
q = k[i].sum(1)
print("판정 대상 포함률 건물 재추출 95%", np.percentile(q[:, 0] / q[:, 1], [2.5, 97.5]).round(1))

serve = pd.read_parquet(f"o4_serve_{'_'.join(months)}.parquet").set_index("i")["ps"]
r = np.log(y["㎡당"]) - serve.reindex(y.index)
ok = r.between(y["lo"], y["hi"]) * 100
print("화면 조건(판 기준일 입력): 전체", round(ok.mean(), 1), "판정 대상", round(ok[y["판정대상"]].mean(), 1))

same = y.groupby(["건물", "계약일", "면적키", "거래금액"])["r"].transform("size") >= 3
print(
    "일괄 매매",
    int(same.sum()),
    "포함",
    round(y.loc[same, "포함"].mean(), 1),
    "| 나머지",
    round(y.loc[~same, "포함"].mean(), 1),
    "나머지 판정 대상",
    round(y.loc[~same & y["판정대상"], "포함"].mean(), 1),
)
m = y[y["판정대상"]].groupby("월")[["포함", "폭"]].mean().round(1)
print(m.T.to_string())
print(seg.round(1).to_string())
w = x[x["월"].between(pd.Period(months[0], "M") - 4, pd.Period(months[0], "M") - 2)]
print("첫 달 표의 칸별 건수", w.groupby(RULE[0]).size().to_dict())
pd.concat(
    [
        seg.reset_index(names="구간"),
        pd.DataFrame(
            [
                {"점검": "합계", "구간": n, "포함": y.loc[c, "포함"].mean(), "폭": y.loc[c, "폭"].mean(), "건수": int(c.sum())}
                for n, c in {"전체": y["하나"].eq("전체"), "1년 안 같은 면적 거래": y["판정대상"], "1년 안 없음": ~y["판정대상"], "일괄 매매": same}.items()
            ]
        ),
    ]
).round(2).to_csv(Path(__file__).parent / f"o5_{part}.csv", index=False)
