"""기준시가 파일이 늦게 올라오는 1 ~ 3월을 재현: 그해 거래에 전년도 값을 붙였을 때의 오차 (노트북 04 입력 · 모델 그대로).

국세청은 12월 말에 고시해 1월 1일부터 적용하지만 공공데이터포털 파일은 2 ~ 3월에 올라온다(2024-02-29 · 2025-03-17 · 2026-03-05 등록).
그때까지 서비스는 전년도 파일로 계산해야 한다.

python o4_lag.py 2026      1 ~ 3월 중개거래로 그해 값과 전년도 값 비교 (약 1분 반)
"""

from pathlib import Path

src = (Path(__file__).resolve().parent / "o4_feat.py").read_text(encoding="utf-8")
a = 't["비율"] = t["㎡당"] / t["기준시가㎡당"]'
assert src.count(a) == 1 and src.count('KIND = sys.argv[1] if len(sys.argv) > 1 else ""') == 1
ins = """
YR = int(sys.argv[1])
_l = t["jibun"].str.split("-", expand=True)
_k = t[["법정동코드", "면적키"]].assign(번지=_l[0].str.zfill(4), 호=_l[1].fillna("0").str.zfill(4), 층=t["층"].astype(float))
_F = {2021: "20210101", 2022: "20220101", 2023: "20230228", 2024: "20240101", 2025: "20250101", 2026: "20260101"}
def _bp(y):
    b = pd.read_parquet(PROC / f"officetel_base_price_seoul_{_F[y]}.parquet"); b = b[b["건물층구분코드"] == "지상층"]
    num = lambda c: pd.to_numeric(b[c], errors="coerce")
    b = pd.DataFrame({"법정동코드": b["법정동코드"], "번지": b["번지"].str.zfill(4), "호": b["호"].str.zfill(4),
                      "층": num("상가건물층주소"), "면적키": num("전용면적").round(), "v": num("고시가격") / 1e4})
    o = pd.Series(np.nan, index=t.index)
    for k in (["법정동코드", "번지", "호", "층", "면적키"], ["법정동코드", "번지", "호", "면적키"], ["법정동코드", "번지", "호"]):
        o = o.fillna(pd.Series(_k[k].merge(b.groupby(k)["v"].median().reset_index(), on=k, how="left")["v"].to_numpy(), index=t.index))
    return o
_y = t["계약일"].dt.year == YR
_same = _bp(YR)[_y]
assert np.isclose(_same, t.loc[_y, "기준시가㎡당"], equal_nan=True).all()  # 노트북 02와 같은 방법
_old = _bp(YR - 1)
print(YR, "값이 있는 비율: 전년도", round(_old[_y].notna().mean() * 100, 1), "올해", round(_same.notna().mean() * 100, 1))
t.loc[_y, "기준시가㎡당"] = _old[_y]
"""
src = (
    src.replace(a, ins + a)
    .replace('KIND = sys.argv[1] if len(sys.argv) > 1 else ""', 'KIND = ""')
    .replace('d.to_parquet({"": "o4_feat", "serve": "o4_feat_serve", "nobulk": "o4_feat_nb"}[KIND] + ".parquet")', 'd.to_parquet(f"lag_{YR}.parquet")')
)
assert "lag_{YR}" in src
src += """
sys.path.insert(0, str(ROOT / "notebook/seoul_officetel/experiments"))
import o4_lib as L
M = pd.period_range(f"{YR}-01", f"{YR}-03", freq="M")
d["구c"] = d["구"].astype("category"); L.TUNED["n_jobs"] = 3
a0 = L.load(); r = []
for nm, x in (("그해 값", a0), ("전년도 값", d)):
    p = L.monthly(x, M, seeds=3); z = x.loc[p["i"]]
    e = L.ape(z["㎡당"], np.exp(p["p0"])); e3 = L.ape(z["㎡당"], np.exp(p["p"])); has = (z["직전경과일"] <= 365).to_numpy()
    r.append((nm, len(z), e.mean(), e3.mean(), e[has].mean(), e[~has].mean()))
print(pd.DataFrame(r, columns=["", "건수", "오차 전체", "시드 3개 평균", "1년 안 거래 있음", "없음"]).round(2).to_string(index=False))
"""
exec(compile(src, "o4_lag", "exec"), {"__name__": "__main__"})
