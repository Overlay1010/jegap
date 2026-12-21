"""고르기: python o8_pick.py <후보> → work/officetel04/o8_<후보>.npy (묶음마다 시드 × 나머지 거래의 오차)"""

import sys

from o8_lib import *

kind = sys.argv[1]
d, m = data()
base = d["거래유형"].ne("직거래") & (d["계약일"] >= "2021-07-01")
out = []
for a, b in FOLDS:
    te = d[d["중개"] & d["나머지"] & d["계약일"].between(a, b)]
    e = []
    for s in range(4):
        cols, g = fit(d, m, kind, base & (d["계약일"] < a), s)
        e.append(ape(te["㎡당"], np.exp(g.predict(te[cols]))))
    out.append(np.stack(e))
np.savez(f"o8_{kind}.npz", *out)
print(kind, [round(x.mean(), 2) for x in out], round(np.mean([x.mean() for x in out]), 3))
