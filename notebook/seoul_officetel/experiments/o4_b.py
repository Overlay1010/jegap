# 노트북 04: 최근 거래 보정 B 세기 비교
import json
from apt_core import merge
from apt_core.models import recent
from jegap_pipeline.collect import ROOT
from o4_lib import *

CFG = json.load(open(ROOT / "models/regression/v2/model_config.json", encoding="utf-8"))["recent"]


def prep(d, w):
    x = d.loc[w["i"], ["계약일", "구", "건물", "면적", "면적키", "층", "거래금액", "㎡당", "직전㎡당", "직전경과일", "건물365㎡당", "구분"]].reset_index(drop=True)
    x = x.assign(p=w["p"].to_numpy(), 월=w["월"].to_numpy())
    x["단지일련번호"] = x["건물"].str[:5] + "-" + x["건물"].str[6:]
    x["전용면적"] = x["면적"]
    x["계약일자"] = x["계약일"]
    x["y"] = x["거래금액"]
    x["r"] = np.log(x["㎡당"]) - x["p"]
    x["기준일"] = merge.serving_date(x["계약일자"]).to_numpy()
    x["공개일"] = recent.published_day(x, CFG["published_share"]).to_numpy()
    return x


if __name__ == "__main__":
    d = load()
    x = prep(d, pd.read_parquet("o4_wf_2023-09_2025-06.parquet"))
    ev = (x["계약일"] >= "2024-01-01").to_numpy()
    h = pd.PeriodIndex(x["계약일"], freq="Q").year * 10 + (x["계약일"].dt.month > 6).to_numpy()
    b = ape(x["㎡당"], np.exp(x["p"]))
    print("매달 다시 배움, 보정 없음", len(x[ev]), b[ev].mean().round(3), "반기", [round(b[ev & (h == k)].mean(), 3) for k in np.unique(h[ev])])
    rows = []
    for tau in (10, 30, 60, 90):
        for win in (120,):
            for sh in ([10, 2, 1], [30, 5, 2], [30, 2, 1], [100, 5, 2]):
                for clip in (0.1, 0.2):
                    c = recent.correction(x[ev], x, {**CFG, "tau_days": tau, "window_days": win, "shrink": sh, "clip": clip})
                    e = ape(x["㎡당"][ev], np.exp(x["p"][ev] + c))
                    rows.append((tau, sh, clip, e.mean(), *[e[h[ev] == k].mean() for k in np.unique(h[ev])]))
    r = pd.DataFrame(rows, columns=["tau", "shrink", "clip", "평균", "24상", "24하", "25상"])
    print(r.sort_values("평균").round(3).head(8).to_string())
    r.sort_values("평균").round(4).to_csv(HERE / "o4_recent.csv", index=False, encoding="utf-8-sig")
    print("아파트 설정 그대로\n", r.iloc[[0]].round(3).to_string())
