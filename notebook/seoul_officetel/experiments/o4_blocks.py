# 노트북 04: 입력 묶음을 하나씩 더해 고르기
import time, pickle
from o4_lib import *

d = load()
t0 = time.time()
cur = list(S0)
cur_e = run(d, cur)
R = []
print("바탕", [round(e.mean(), 3) for e in cur_e], round(time.time() - t0), "초", flush=True)
E0 = {"바탕": cur_e}
for name, cols in BLOCKS.items():
    e = run(d, cur + cols)
    c = compare(cur_e, e)
    E0[name] = e
    print(name, [round(x.mean(), 3) for x in e], c, round(time.time() - t0), "초", flush=True)
    if c["통과"]:
        cur += cols
        cur_e = e
print("고른 입력", cur)
pickle.dump({"cols": cur, "E": E0}, open("o4_blocks.pkl", "wb"))
