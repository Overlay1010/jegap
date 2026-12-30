"""오피스텔 모델 다시 만들기(2026-12-21) 입력
python o9_feat.py      → work/officetel04/o9_feat.parquet (o4_feat과 같은 줄)
python o9_feat.py old  → o9_old.parquet (2017 ~ 2020 거래를 학습에 넣어 보려고 만든 줄)

지금 모델이 못 쓰던 것 — ① 2016 ~ 2020 거래(officetel_trade_2016_2020.parquet) ② 1년 넘은 같은 건물 거래 ③ 조건이 비슷한 다른 건물의 실제 거래 ④ 직거래
모두 계약일 30일 전까지의 거래로만. 가격 수준은 '구 시세'(구의 최근 120일 가운데값)로 맞춰 옛 거래도 지금 값으로 옮긴다.
반감기 · 거리 폭은 결과를 보기 전에 정한 값이고 고르지 않았다: 건물 1년 · 같은 면적 2년, 거리 700m · 연식 5년 · 면적 exp(0.25)
"""

from o8_lib import *

from apt_core import officetel as of

YEAR = 365
SCALES = {"짧은건물": (90, 0.2), "넓은건물": (3 * YEAR, 0.5), "좁은건물": (YEAR, 0.05)}  # 반감기(일), 면적 폭


def sources():
    src = of.read(ROOT / "data/officetel_seoul", ROOT / "data/external/boundary/seoul_dong.geojson")
    src["levels"] = [pd.concat([v[v["연도"] == 2020].assign(연도=2016), v], ignore_index=True) for v in src["levels"]]  # 2016 ~ 2019 거래에는 2020년 값
    o = pd.read_parquet(ROOT / "data/officetel_seoul/processed/officetel_trade_2016_2020.parquet")  # 해제 거래는 뺀 것
    lot = o["jibun"].str.split("-", expand=True).reindex(columns=[0, 1])
    area = o["excluUseAr"].astype(float)
    dong = {k: v + "00" for k, v in of.dong_table(ROOT / "data/external/boundary/seoul_dong.geojson").items()}
    old = pd.DataFrame(
        {
            "계약일": o["계약일"],
            "거래금액": o["거래금액"],
            "건물": of.building_id(o),
            "구": o["sggCd"].map(of.SEOUL_GU),
            "법정동코드": [dong.get(k) for k in zip(o["sggCd"], o["umdNm"], strict=True)],
            "번지": lot[0].str.zfill(4),
            "호": lot[1].fillna("0").str.zfill(4),
            "면적": area,
            "면적키": area.round(),
            "층": pd.to_numeric(o["floor"], errors="coerce"),
            "준공": pd.to_numeric(o["buildYear"], errors="coerce"),
            "거래유형": "빈칸",
            "㎡당": o["거래금액"] / area,
        }
    )
    old["기준시가㎡당"] = of.base_price(old, src["levels"], old["계약일"])
    geo = src["trades"].drop_duplicates("건물").set_index("건물")[["위도", "경도"]]
    return src, pd.concat([old.join(geo, on="건물"), src["trades"]], ignore_index=True), len(old)


def trailing(gu, day, v, qgu, qday, window=120):
    """구의 [기준일 − 120일, 기준일 − 30일] 가운데값 (날짜 × 구마다 한 번)"""
    out = np.full(len(qgu), np.nan)
    for g in np.unique(qgu):
        k = (gu == g) & ~np.isnan(v)
        o = np.argsort(day[k], kind="stable")
        dd, vv = day[k][o], v[k][o]
        q = np.flatnonzero(qgu == g)
        u, back = np.unique(qday[q], return_inverse=True)
        med = [np.median(vv[a:b]) if b - a >= 5 else np.nan for a, b in zip(np.searchsorted(dd, u - window), np.searchsorted(dd, u - 30, "right"), strict=True)]
        out[q] = np.array(med)[back]
    return out


def wmean(w, v):
    ok = ~np.isnan(v)
    s = w[ok].sum()
    return (w[ok] @ v[ok] / s if s > 1e-6 else np.nan), s


def main():
    src, a, n_old = sources()
    OLD = len(sys.argv) > 1
    sel = np.flatnonzero(a["계약일"].ge("2017-01-01").to_numpy() & (np.arange(len(a)) < n_old)) if OLD else np.arange(n_old, len(a))
    pos = np.full(len(a), -1)
    pos[sel] = np.arange(len(sel))
    t = a.iloc[sel].reset_index(drop=True)
    out = pd.DataFrame(index=t.index)
    rows = t.assign(기준일=t["계약일"])

    # ① 2016 ~ 2020까지 넣어 다시 계산한 입력 (지금 28칸과 같은 이름 뒤에 _긴)
    f = of.features(rows, {**src, "trades": a})
    for c in [*LAST, "건물180비율", "건물180㎡당", "건물180건수", "건물365비율", "건물365㎡당", "건물365건수", "건물추정㎡당", "직전3건중위㎡당", "같은면적1년건수"]:
        out[c + "_긴"] = f[c].to_numpy()

    out["전세㎡당_고침"] = f["전세㎡당"].to_numpy()  # 같은 날 전세가 여러 건이면 원본 순서의 마지막 (o7_expected.py와 같음)

    day = a["계약일"].to_numpy("datetime64[D]").astype(int)
    gu, bld = pd.factorize(a["구"])[0], pd.factorize(a["건물"])[0]
    p, r = np.log(a["㎡당"].to_numpy(float)), np.log((a["㎡당"] / a["기준시가㎡당"]).to_numpy(float))
    ref = a["거래유형"].ne("직거래").to_numpy()
    lp, lr = trailing(gu[ref], day[ref], p[ref], gu, day), trailing(gu[ref], day[ref], r[ref], gu, day)  # 그때의 구 시세 (㎡당, 기준시가 대비)
    dp, dr = p - lp, r - lr  # 구 시세보다 얼마나 비싼가
    area, key = np.log(a["면적"].to_numpy(float)), a["면적키"].to_numpy()
    built, lat, lon = a["준공"].to_numpy(float), np.radians(a["위도"].to_numpy(float)), np.radians(a["경도"].to_numpy(float))
    logb = np.log(a["기준시가㎡당"].to_numpy(float))
    order = np.flatnonzero(ref)[np.argsort(day[ref], kind="stable")]
    by = pd.Series(order).groupby(bld[order]).apply(np.array).to_dict()
    direct = np.flatnonzero(~ref)
    direct = pd.Series(direct[np.argsort(day[direct], kind="stable")]).pipe(lambda s: s.groupby(bld[s.to_numpy()]).apply(np.array)).to_dict()
    recent_ = order[day[order] >= day[sel].min() - YEAR]

    names = ["긴건물_기준시가", "긴건물_㎡당", "긴건물_무게", "긴면적_기준시가", "긴면적_㎡당", "긴면적_무게"]
    names += [f"{k}_{c}" for k in SCALES for c in ("기준시가", "㎡당")] + ["긴임대_㎡당", "긴임대_무게", "긴면적임대_㎡당"]
    n_old_names = len(names)
    names += ["닮은_기준시가", "닮은_㎡당", "닮은_무게", "직거래㎡당", "직거래경과일"]
    v = np.full((len(t), len(names)), np.nan)
    assert n_old_names == 15 and len(names) == 20
    # 전월세 (보증금 + 월세 환산, 구의 최근 전월세 수준으로 맞춤)
    rent = src["rents"].sort_values("계약일", kind="stable").reset_index(drop=True)
    rday, rarea, rkey = rent["계약일"].to_numpy("datetime64[D]").astype(int), np.log(rent["면적"].to_numpy(float)), rent["면적키"].to_numpy()
    rv = np.log(((rent["deposit"] + rent["monthlyRent"] * 12 / of.RENT_YIELD) / rent["면적"]).clip(lower=1).to_numpy(float))
    code = pd.Series(bld, index=a["건물"]).groupby(level=0).first()
    rb, rg = rent["건물"].map(code).to_numpy(float), pd.factorize(rent["건물"].str[:5])[0]
    gcode = dict(zip(rent["건물"].str[:5], rg))
    rlevel = trailing(rg, rday, rv, rg, rday)
    rnow = trailing(rg, rday, rv, t["건물"].str[:5].map(gcode).to_numpy(), day[sel])
    k = np.flatnonzero(~np.isnan(rb))
    rby = pd.Series(k).groupby(rb[k].astype(int)).apply(np.array).to_dict()
    q_all = pd.Series(sel).groupby(bld[sel]).apply(np.array).to_dict()
    for b, qs in q_all.items():
        mine, dd = by.get(b, np.array([], int)), direct.get(b, np.array([], int))
        i0 = qs[0]
        near = np.array([], int)
        if not np.isnan(lat[i0]):
            m = recent_[bld[recent_] != b]
            dist = 6371 * np.hypot(lat[m] - lat[i0], (lon[m] - lon[i0]) * np.cos(lat[i0]))
            k = dist <= 2.5
            near, wd = m[k], np.exp(-dist[k] / 0.7)
            nd = day[near]
        for i in qs:
            e = v[pos[i]]
            h = mine[day[mine] <= day[i] - 30]
            if len(h):
                age = day[i] - day[h]
                w = 0.5 ** (age / YEAR) * np.exp(-np.abs(area[h] - area[i]) / 0.2)
                x, e[2] = wmean(w, dr[h])
                e[0], e[1] = x + lr[i] + logb[i], wmean(w, dp[h])[0] + lp[i]
                for n, (half, wide) in enumerate(SCALES.values()):
                    w = 0.5 ** (age / half) * np.exp(-np.abs(area[h] - area[i]) / wide)
                    e[6 + 2 * n], e[7 + 2 * n] = wmean(w, dr[h])[0] + lr[i] + logb[i], wmean(w, dp[h])[0] + lp[i]
                s = h[key[h] == key[i]]
                if len(s):
                    w = 0.5 ** ((day[i] - day[s]) / (2 * YEAR))
                    x, e[5] = wmean(w, dr[s])
                    e[3], e[4] = x + lr[i] + logb[i], wmean(w, dp[s])[0] + lp[i]
            h = rby.get(b, np.array([], int))
            h = h[: np.searchsorted(rday[h], day[i] - 30, "right")]
            if len(h):
                w = 0.5 ** ((day[i] - rday[h]) / YEAR) * np.exp(-np.abs(rarea[h] - area[i]) / 0.2)
                x, e[13] = wmean(w, rv[h] - rlevel[h])
                e[12] = x + rnow[pos[i]]
                s = h[rkey[h] == key[i]]
                if len(s):
                    e[14] = wmean(0.5 ** ((day[i] - rday[s]) / (2 * YEAR)), rv[s] - rlevel[s])[0] + rnow[pos[i]]
            if len(near):
                lo, hi = np.searchsorted(nd, day[i] - YEAR), np.searchsorted(nd, day[i] - 30, "right")
                s = near[lo:hi]
                w = wd[lo:hi] * np.exp(-np.nan_to_num(np.abs(built[s] - built[i]), nan=10) / 5) * np.exp(-np.abs(area[s] - area[i]) / 0.25)
                x, e[17] = wmean(w, dr[s])
                e[15], e[16] = x + lr[i] + logb[i], wmean(w, dp[s])[0] + lp[i]
            s = dd[(day[dd] <= day[i] - 30) & (key[dd] == key[i])]
            if len(s):
                e[18], e[19] = a["㎡당"].iat[s[-1]], day[i] - day[s[-1]]
    for j, c in enumerate(names):
        out[c] = np.exp(v[:, j]) if c.split("_")[-1] in ("기준시가", "㎡당") and "무게" not in c else v[:, j]

    # 화면에 있던 집: 같은 건물 · 전용면적이 그 전 5년 안에 거래됨 (직거래 포함)
    u = a[["건물", "면적", "계약일"]].drop_duplicates().sort_values("계약일")
    q = t[["건물", "면적", "계약일"]].reset_index().sort_values("계약일")
    j = pd.merge_asof(q, u.assign(앞=u["계약일"]), on="계약일", by=["건물", "면적"], allow_exact_matches=False).set_index("index")["앞"]
    out["화면"] = ((t["계약일"] - j.reindex(t.index)).dt.days <= 1826).to_numpy()
    if OLD:
        new = [c for c in COLS if c + "_긴" not in out]
        out = pd.concat([out, f[new].reset_index(drop=True), t[["계약일", "거래유형", "㎡당", "건물"]]], axis=1)
        out.to_parquet("o9_old.parquet")
        print(out.shape, out.groupby(out["계약일"].dt.year).size().to_dict())
        return
    d = load()
    assert len(d) == len(out) and np.allclose(d["㎡당"], t["㎡당"])
    out.index = d.index
    out.to_parquet("o9_feat.parquet")
    e = d[d["중개"] & (d["계약일"] >= "2024-01-01") & (d["계약일"] < "2025-07-01")].join(out)
    for c in ["직전㎡당", "직전㎡당_긴", "긴건물_기준시가", "긴건물_㎡당", "긴면적_기준시가", "긴면적_㎡당", "짧은건물_기준시가", "넓은건물_기준시가", "좁은건물_기준시가", "긴임대_㎡당", "긴면적임대_㎡당"]:
        ok = e[c].notna()
        rest = ok & ~(e["직전경과일"] <= 365)
        print(f"{c:12s} 있음 {ok.mean() * 100:5.1f}%  오차 {ape(e['㎡당'], e[c])[ok].mean():5.1f}  | 나머지: 있음 {rest.sum() / (~(e['직전경과일'] <= 365)).sum() * 100:5.1f}%  오차 {ape(e['㎡당'], e[c])[rest].mean():5.1f}")


if __name__ == "__main__":
    main()
