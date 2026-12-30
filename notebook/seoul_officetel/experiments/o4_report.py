# 노트북 04: work/officetel04의 결과를 요약 csv로
import pickle
from o4_lib import *

R = lambda n: pickle.load(open(n, "rb"))


def rows(steps, kind):  # [(이름, 견줄 결과, 새 결과)]
    out = []
    for n, a, b in steps:
        c = compare(a, b)
        out.append(
            {
                "시험": kind,
                "이름": n,
                **{f"{k} MAPE": round(float(e.mean()), 3) for k, e in zip(("2024상", "2024하", "2025상"), b)},
                **{f"{k} 줄어든 폭": float(v) for k, v in zip(("2024상", "2024하", "2025상"), c["묶음별"])},
                "평균 줄어든 폭": float(c["평균"]),
                "표준오차": float(c["표준오차"]),
                "판정": "통과" if c["통과"] else "탈락",
            }
        )
    return out


E = R("o4_blocks.pkl")["E"]
cur, steps = E["바탕"], []
for n in BLOCKS:
    steps.append((n, cur, E[n]))
    cur = E[n] if compare(cur, E[n])["통과"] else cur
out = rows(steps, "입력 묶음")
F = {**R("o4_form_A.pkl"), **R("o4_form_B.pkl")}
b = F.pop("기본(㎡당, 제곱)")
out += rows([(n, b, e) for n, e in F.items()], "형태 · 손실")
d = load()
C = R("o4_confirm.pkl")
er = {k: [np.stack([ape(d[d["중개"] & d["계약일"].between(*f)]["㎡당"], np.exp(p)) for p in P]) for f, P in zip(FOLDS, v)] for k, v in C.items()}
out += rows([("조정한 설정 (새 시드)", er["기본 후버"], er["조정"])], "설정")
out += rows([("일괄 매매를 학습 · 참고 거래에서 뺌", R("o4_bulk_now.pkl"), R("o4_bulk_drop.pkl"))], "학습 대상")
pd.DataFrame(out).to_csv(HERE / "o4_select.csv", index=False, encoding="utf-8-sig")
T = sorted(R("o4_tune_0.pkl") + R("o4_tune_1.pkl"), key=lambda x: x[0])
pd.DataFrame([{"평균 MAPE": round(float(m), 3), **p} for m, _, p in T]).to_csv(HERE / "o4_tune.csv", index=False, encoding="utf-8-sig")
