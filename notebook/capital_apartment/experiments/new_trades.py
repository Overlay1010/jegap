"""2027-01-02에 새로 받은 거래로 경기 · 인천 아파트의 2026-11 · 12월 오차를 다시 잰다. 서비스 코드(capital.month_oof · bands) 그대로.

    python notebook/capital_apartment/experiments/new_trades.py predict   # 달별 예측 잔차 (잎 288 · 72)
    python notebook/capital_apartment/experiments/new_trades.py judge

결과를 보기 전에 정한 규칙 (2027-01-02)
- 지켜보기다. 결과가 어떻든 모델 · 보정 · 범위 식을 바꾸지 않는다. 정식 재확인은 1월 말 새 거래(보정 B · 잎 288), 범위 식은 3월 말 그대로
- 모델 = 그달에 서비스했을 모델: 11월은 9월까지, 12월은 10월까지의 거래(2026-12-25에 받은 것)로 배운 것. 다시 배우지 않는다
- 대상 = 경기 · 인천 중개거래 전체, 최근 거래 보정 뒤. 입력은 그날 걸려 있던 판의 것
- 11월은 신고 기한(30일)이 지나 거의 다 찼다. 12월은 기한이 남아 일찍 신고된 거래뿐이라 참고로만 본다.
  대신 12월은 어떤 시험에서도 본 적 없는 달이다 (11월은 노트북 14의 마지막 확인에 들어 있었다)
- 1월 말에 먼저 들여다볼 신호 (하나라도 걸리면 그렇게 적는다)
  ① 12월 오차(경기 + 인천)가 잎 72 모델보다 0.05%p 넘게 높다
  ② 어느 시도든 11월이나 12월 오차가 2026-07 ~ 10월보다 0.5%p 넘게 높다
  ③ 어느 시도든 11월이나 12월 80% 범위 포함률이 78% 아래다
"""

import sys

import pandas as pd
from apt_core.models import regression
from jegap_pipeline import capital
from jegap_pipeline.collect import ROOT, WORK
from jegap_pipeline.run import MODEL_FILE
from leaves_range import rows

OUT = ROOT / "data/snapshots/capital/2027-01/new_trades"
MODELS = {288: ROOT / "work/models_capital", 72: ROOT / "work/models_capital_72"}
NEW = pd.period_range("2026-11", "2026-12", freq="M")


def predict() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cfg, src = capital.config(), capital.source(WORK / "2027-01-02", pd.Period("2027-01", "M"))
    for n, folder in MODELS.items():
        old = pd.read_parquet(folder / "oof_served.parquet")
        old = old[~old["월"].astype(str).isin(NEW.astype(str))]
        new = [capital.month_oof(m, src, regression.load_model(folder / str(m) / MODEL_FILE), cfg) for m in NEW]
        pd.concat([old, *(o.assign(월=o["월"].astype(str)) for o in new)], ignore_index=True).to_parquet(OUT / f"oof_{n}.parquet", index=False)
        print(f"잎 {n}", {str(m): len(o) for m, o in zip(NEW, new, strict=True)}, "보정 전", [capital.mape(o) for o in new], flush=True)


def judge() -> None:
    d = {n: rows(OUT / f"oof_{n}.parquet", "2026-12") for n in MODELS}
    cols = ["오차", "포함", "폭"]
    for n, x in d.items():
        x["때"] = x["월"].astype(str).where(x["월"] >= "2026-11", "2026-07 ~ 10")
        d[n] = x[x["월"] >= "2026-07"]
    a, b = d[288], d[72]
    if len(a) != len(b) or not (a["y"].to_numpy() == b["y"].to_numpy()).all():
        sys.exit("두 표의 거래가 다르다")
    area = {n: x.groupby(["시도", "때"])[cols].mean() for n, x in d.items()}
    both = {n: x.groupby("때")[cols].mean() for n, x in d.items()}
    count = a.groupby(["시도", "때"]).size().rename("거래")
    print(pd.concat(area, axis=1).round(2).join(pd.concat({"": count.to_frame()}, axis=1)).to_string())
    print(pd.concat(both, axis=1).round(3).to_string())
    print(a.groupby(["때", "가격대"], observed=True)[cols].mean().round(2).unstack("때").to_string())
    print("10% 넘게 틀린 비율", a.groupby("때")["오차"].apply(lambda s: 100 * s.gt(10).mean()).round(2).to_dict())
    print("치우침(실제 ÷ 예상 - 1, 가운데값 %)", (100 * a.groupby(["시도", "때"])["r"].median()).round(2).to_dict())
    # 단지를 다시 뽑아 12월 차이(288 - 72)가 얼마나 흔들리는지
    dec = a["때"].eq("2026-12").to_numpy()
    g = pd.DataFrame({"id": a["단지일련번호"].to_numpy()[dec], "d": (a["오차"].to_numpy() - b["오차"].to_numpy())[dec]}).groupby("id")["d"].agg(["sum", "size"])
    boot = [(s := g.sample(len(g), replace=True, random_state=i))["sum"].sum() / s["size"].sum() for i in range(500)]
    gap = both[288]["오차"] - both[72]["오차"]
    print(f"12월 차이 {gap['2026-12']:+.3f}%p, 95% 구간 {pd.Series(boot).quantile([0.025, 0.975]).round(3).tolist()}")
    t = area[288].unstack("때")
    worse = t["오차"][["2026-11", "2026-12"]].sub(t["오차"]["2026-07 ~ 10"], axis=0)
    signs = {
        "① 12월 오차가 잎 72보다 높음": gap["2026-12"] > 0.05,
        "② 7 ~ 10월보다 0.5%p 넘게 높음": bool((worse > 0.5).any(axis=None)),
        "③ 포함률 78% 아래": bool((t["포함"][["2026-11", "2026-12"]] < 78).any(axis=None)),
    }
    print("\n".join(f"{k}: {'걸림' if v else '괜찮음'}" for k, v in signs.items()))


if __name__ == "__main__":
    {"predict": predict, "judge": judge}[sys.argv[1]]()
