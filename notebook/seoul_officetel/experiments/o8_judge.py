"""고르기 표 (o8_pick.py를 후보마다 돌린 뒤). 통과가 없어 채택 판정은 하지 않았다. 결과: o8_pick.csv"""

from o8_lib import *

load_ = lambda k: list(np.load(f"o8_{k}.npz").values())  # noqa: E731
now, r = load_("지금"), []
for k in ["전용", "가림", "가림+", "전용~주변", "가림~주변", "가림+~주변"]:
    x = load_(k)
    df = np.stack([o.mean(1) - n.mean(1) for o, n in zip(now, x)])
    mean, se, up = df.mean(), df.mean(0).std(ddof=1) / 2, int((df.mean(1) > 0).sum())
    r.append(
        [
            k,
            *[round(v.mean(), 2) for v in x],
            *df.mean(1).round(2),
            round(mean, 3),
            round(se, 3),
            "통과" if mean >= 0.2 and up >= 2 and mean > 2 * se else "탈락",
        ]
    )
r.insert(0, ["지금 모델", *[round(v.mean(), 2) for v in now], *[""] * 6])
t = pd.DataFrame(r, columns=["후보", "2024상", "2024하", "2025상", "줄어든 폭 2024상", "2024하", "2025상", "평균 줄어든 폭", "표준오차", "판정"])
t.to_csv(HERE8 / "o8_pick.csv", index=False, encoding="utf-8-sig")
print(t.to_string(index=False))
