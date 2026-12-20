"""공용 코드(apt_core.officetel)가 노트북 04 · 05 · 06과 같은지 보는 비교용 표본 → packages/apt-core/tests/officetel_*.parquet

노트북 02의 '직전 전세'는 순서를 지키지 않는 정렬이라, 같은 날 전세가 여러 건이면(매매의 1.5%) 그중 아무거나 골랐다 — 컴퓨터마다 달라질 수 있다.
서비스는 원본 줄 순서의 마지막 것을 쓴다 → 여기서 노트북 방식 그대로 정렬만 고쳐 달별 예측을 다시 만들고(성적도 다시 잼) 표본으로 쓴다.

python o7_expected.py 2023-09_2024-08     달별 예측 (세 구간을 따로 돌린다, 각 2분쯤)
python o7_expected.py                     합쳐서 성적 비교 · 표본 저장
"""

import o4_lib
from o5_lib import *
from o6_similar import AXES, buildings, near, space

ROOT = HERE5.parents[2]
OUT = ROOT / "packages/apt-core/tests"
PARTS = ["2023-09_2024-08", "2024-09_2025-07", "2025-08_2026-06"]


def stable():
    """노트북 02의 직전 전세 셀 그대로, 정렬만 원본 순서를 지키게."""
    d = load()
    r = pd.read_parquet(ROOT / "data/officetel_seoul/processed/officetel_rent_raw.parquet", columns=["sggCd", "umdNm", "jibun", "offiNm", "excluUseAr", "deposit", "monthlyRent", "계약일"])
    r["건물"], r["면적키"] = r["sggCd"] + "|" + r["umdNm"] + "|" + r["jibun"] + "|" + r["offiNm"], r["excluUseAr"].astype(float).round()
    js = r[r["monthlyRent"] == 0].assign(사용가능일=lambda x: x["계약일"] + pd.to_timedelta(30, unit="D"))
    js = js.sort_values("사용가능일", kind="stable").drop_duplicates(["건물", "면적키", "사용가능일"], keep="last").rename(columns={"계약일": "전세계약일"})
    q = d[["건물", "면적키", "계약일"]].reset_index().sort_values("계약일", kind="stable")
    j = pd.merge_asof(q, js[["건물", "면적키", "사용가능일", "전세계약일", "deposit"]], left_on="계약일", right_on="사용가능일", by=["건물", "면적키"]).set_index("index")
    v = j["deposit"].where((j["계약일"] - j["전세계약일"]).dt.days <= 365).reindex(d.index)
    return d.assign(**{"전세㎡당": v / d["면적"]})


if len(sys.argv) > 1:
    o4_lib.TUNED.update(n_jobs=2, deterministic=True, force_row_wise=True)  # 스레드 수와 상관없이 같은 값 (공용 코드와 같은 설정)
    o4_lib.monthly(stable(), pd.period_range(*sys.argv[1].split("_"), freq="M"), seeds=1).to_parquet(f"o7_{sys.argv[1]}.parquet")
    sys.exit()

old = ["o4_wf_2023-09_2025-06.parquet", "o4_fin_2025-07_2025-12.parquet", "o4_fin_2026-01_2026-06.parquet"]
for name, files in {"노트북": old, "정렬 고침": [f"o7_{p}.parquet" for p in PARTS]}.items():
    x = rows(files)
    for part, m in {"검증": VALID, "시험": TEST}.items():
        y = by_table(x, m, SEGS["직전 × 흐름"], 3, 0.08)
        e, has, last = 100 * np.abs(np.exp(-y["r"]) - 1), y["판정대상"], y["직전가"].notna()
        ok = y["r"].between(y["lo"], y["hi"]) * 100
        print(name, part, f"오차 전체 {e.mean():.2f} · 직전가 있음 {e[last].mean():.2f} · 비교해 줄 집 {e[has].mean():.2f} | 포함률 비교해 줄 집 {ok[has].mean():.1f} · 전체 {ok.mean():.1f}")

d = stable()
y = y[y["월"].eq(pd.Period("2026-06"))][["p", "lo", "hi", "직전", "흐름"]]  # 정렬 고침의 2026-06월
pick = y.index.union(d.sample(2000, random_state=0).index)
e = d.loc[pick, list(dict.fromkeys(["계약일", "구", "건물", "면적", "층", "거래금액", *[c for c in COLS if c != "구c"]]))].join(y)
e.index.name = "줄"  # 해제 거래를 뺀 매매 원본의 줄 번호
e.reset_index().to_parquet(OUT / "officetel_expected.parquet", index=False)

b = buildings()
b = b[b["거래"] > 0]
n = near(space(b), b["구"].astype(str).to_numpy())
s = b[["구", "위도", "경도", *sum(AXES.values(), [])]].astype({"구": str})
for i in range(n.shape[1]):
    s[f"이웃{i + 1}"] = b.index[n[:, i]]
s.reset_index().to_parquet(OUT / "officetel_similar_expected.parquet", index=False)
print(len(e), "줄 ·", len(y), "예측 ·", len(s), "건물")
