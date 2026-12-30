"""고르기 표: python o9_table.py → o9_pick.csv.  '기준 이름'과 견준 줄어든 폭(%p, +가 좋아짐)"""

from o9_run import *

d = data9()
TE = [d[d["중개"] & d["화면"] & d["계약일"].between(a, b)] for a, b in FOLDS]
ALL = [d[d["중개"] & d["계약일"].between(a, b)] for a, b in FOLDS]


def err(files):
    """모델이 여럿이면 log 예측을 평균. 묶음마다 (시드 × 화면에 있던 집)의 오차"""
    z = [list(np.load(f"o9_{f}.npz").values()) for f in files]
    out = []
    for i, te in enumerate(ALL):
        p = np.mean([x[i][:4] if len(x[i]) >= 4 else x[i][[0] * 4] for x in z], axis=0)
        out.append(np.stack([ape(te["㎡당"], np.exp(q)) for q in p])[:, te["화면"].to_numpy()])
    return out


def row(name, files, base):
    e, o, r = err(files), err(base), {"시험": name}
    judge = [(te["직전경과일"] <= 365).to_numpy() for te in TE]
    for nm, pick in (("전체", lambda k: slice(None)), ("비교해 줄 집", lambda k: judge[k]), ("나머지", lambda k: ~judge[k])):
        r[nm] = np.mean([x[:, pick(k)].mean() for k, x in enumerate(e)])
        df = np.stack([x[:, pick(k)].mean(1) - y[:, pick(k)].mean(1) for k, (x, y) in enumerate(zip(o, e))])
        r[nm + " 줄어든 폭"] = df.mean()
        if nm == "전체":
            r["묶음"], r["표준오차"] = int((df.mean(1) > 0).sum()), df.mean(0).std(ddof=1) / 2
    main = r["전체 줄어든 폭"] >= 0.05 and r["묶음"] >= 2 and r["전체 줄어든 폭"] > 2 * r["표준오차"]
    r["판정"] = "통과" if main or (r["나머지 줄어든 폭"] >= 0.2 and r["비교해 줄 집 줄어든 폭"] > -0.03) else "탈락"
    return r


if __name__ == "__main__":
    has = lambda n: Path(f"o9_{n}.npz").exists()  # noqa: E731
    steps = [("지금", "과거"), ("과거", "이력"), ("지금", "이력"), ("지금", "이력만"), ("이력", "여러폭"), ("이력", "임대이력"), ("이력", "닮은"), ("닮은", "직거래")]
    t = [row(f"{a} → {b}", [b + "_lgb"], [a + "_lgb"]) for a, b in steps if has(b + "_lgb") and has(a + "_lgb")]
    t += [row(f"이력 → {m}", [f"이력_{m}"], ["이력_lgb"]) for m in ("lgb최근", "lgb2021", "lgb2020", "lgb2019", "lgb2018", "lgb2017") if has(f"이력_{m}")]
    t += [row(f"이력 2021부터 → {m}", [f"이력_{m}"], ["이력_lgb2021"]) for m in ("lgb2020", "직선잎", "무작위", "천천히", "cat") if has(f"이력_{m}")]
    for s in ("이력", "닮은"):
        for m in ("cat", "xgb"):
            if has(f"{s}_{m}"):
                t.append(row(f"{s} {m}만", [f"{s}_{m}"], [s + "_lgb"]))
        mix = [f"{s}_{m}" for m in ("lgb", "cat", "xgb") if has(f"{s}_{m}")]
        if len(mix) > 1:
            t.append(row(f"{s} 섞기 {len(mix)}", mix, [s + "_lgb"]))
            t.append(row(f"{s} 섞기 {len(mix)} (지금 모델과)", mix, ["지금_lgb"]))
    t = pd.DataFrame(t).round(3)
    t.to_csv(HERE8 / "o9_pick.csv", index=False, encoding="utf-8-sig")
    print(t.to_string(index=False))
