# 노트북 04: 맞히는 값의 형태 · 손실 (A, B 나눠 돌림)
import sys, time, pickle
from o4_lib import *

d = load()
t0 = time.time()
par = {**PAR, "n_jobs": 3}
jobs = {
    "A": {"기본(㎡당, 제곱)": ({}, y_log), "총액": ({}, y_price), "기준값과의 차이": ({}, y_diff)},
    "B": {
        "절댓값 오차": ({"objective": "regression_l1"}, y_log),
        "후버": ({"objective": "huber", "alpha": 0.1}, y_log),
        "차이 + 절댓값": ({"objective": "regression_l1"}, y_diff),
        "차이 + 후버": ({"objective": "huber", "alpha": 0.1}, y_diff),
    },
}[sys.argv[1]]
E = {}
for n, (p, y) in jobs.items():
    E[n] = run(d, COLS, par={**par, **p}, target=y)
    print(n, [round(float(e.mean()), 3) for e in E[n]], round(time.time() - t0), "초", flush=True)
pickle.dump(E, open(f"o4_form_{sys.argv[1]}.pkl", "wb"))
