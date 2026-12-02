"""전세 · 월세 Feature (06_feature_merge 셀 8 · 9 이식, 레지스트리 source = 06_rent(확정월)).

시점 규칙: 전월세도 계약 후 30일 신고라 m월 행은 m-2월까지의 전월세 · 매매만 쓴다 (TRADE_LAG = 2).
정의 (V1 05_rent 그대로): 전세 = 월세 0, 전세평당가 = 보증금 / 평. 단지 → 법정동 → 자치구 순으로 값이 있는 곳을 쓰고,
단지는 3 · 6개월 창에서 3건 이상일 때만. 전세가율 = 전세평당가 / 같은 범위 매매평당가 (매매 = market.trade_pool).
V2에서 바꾼 점 (노트북 잘라내기 검증에서 발견): 동 · 단지 패널은 그 그룹이 처음 관측된 달부터 만든다
(전체 기간으로 만들면 나중에 처음 거래가 생기는 동에 과거 0건 행이 생겨 미래 정보가 섞임), 월세 Feature는 전세 패널에 바깥 결합.

서빙: 패널 끝 달 = max(전월세 자료 마지막 달, 대상 행 마지막 달). 질의 달이 자료보다 뒤여도 그 달 행이 생겨
m-2월 값이 그대로 들어간다 (V2 학습은 두 달이 같아 결과 동일).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from apt_core.features.market import PYEONG, TRADE_LAG, check_until, lag_label

ROLLING_WINDOWS = (3, 6)
PRICE_MIN_MONTHS = {3: 2, 6: 3}
APT_MIN_TRADES = 3
_V1_LABELS = ["전월", "과거3개월", "과거6개월"]
_NAMES = ["전세평당가", "전세거래량", "전세가율", "전세피처출처", "월세거래량", "월세비중"]
COLUMNS = [f"{n}_{lag_label(lbl, TRADE_LAG)}" for lbl in _V1_LABELS for n in _NAMES]
MODEL_COLUMNS = [c for c in COLUMNS if not c.startswith("전세피처출처")]  # 출처는 ablation


def clean(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """국토부 전월세 원본 → (전월세 표, 전세 표). 노트북 셀 8 그대로."""
    rent = raw.replace(["nan", "None", "null", ""], pd.NA)
    for col in ["dealYear", "dealMonth", "dealDay", "deposit", "monthlyRent", "excluUseAr"]:
        rent[col] = pd.to_numeric(rent[col].astype("string").str.replace(",", "", regex=False), errors="coerce")
    for col in ["aptNm", "umdNm"]:
        rent[col] = rent[col].astype("string").str.strip()
    rent["sggCd"] = rent["sggCd"].astype("string").str.split(".").str[0].str.zfill(5)
    rent["aptSeq"] = rent["aptSeq"].astype("string").str.strip()
    day = pd.to_datetime({"year": rent["dealYear"], "month": rent["dealMonth"], "day": rent["dealDay"]}, errors="coerce")
    rent["거래월일자"] = day.dt.to_period("M").dt.to_timestamp()
    rent["계약유형"] = pd.Series(pd.NA, index=rent.index, dtype="string")
    rent.loc[rent["monthlyRent"].eq(0), "계약유형"] = "전세"
    rent.loc[rent["monthlyRent"].gt(0), "계약유형"] = "월세"
    jeonse = rent[rent["계약유형"].eq("전세") & rent["deposit"].gt(0) & rent["excluUseAr"].gt(0) & rent["거래월일자"].notna()].copy()
    jeonse["전세평당가"] = jeonse["deposit"] / (jeonse["excluUseAr"] / PYEONG)
    return rent, jeonse


def _panel(monthly, group_cols, count_cols, months):
    # 그룹이 처음 관측된 달부터만 행을 만든다 (모듈 설명 참고)
    panel = (
        monthly[group_cols]
        .drop_duplicates()
        .merge(pd.DataFrame({"거래월일자": months}), how="cross")
        .merge(monthly, on=group_cols + ["거래월일자"], how="left", validate="one_to_one")
    )
    first = monthly.groupby(group_cols)["거래월일자"].min().rename("_first").reset_index()
    panel = panel.merge(first, on=group_cols, how="left")
    panel = panel[panel["거래월일자"] >= panel["_first"]].drop(columns="_first")
    for col in count_cols:
        panel[col] = panel[col].fillna(0).astype("int64")
    return panel.sort_values(group_cols + ["거래월일자"]).reset_index(drop=True)


def _roll(panel, group_cols, col, lag, window, min_periods, how):
    shifted = panel.groupby(group_cols, sort=False)[col].shift(lag)
    r = shifted.groupby([panel[c] for c in group_cols], sort=False).rolling(window, min_periods=min_periods)
    r = r.median() if how == "median" else r.sum()
    return r.reset_index(level=list(range(len(group_cols))), drop=True).reindex(panel.index)


def _lagged(panel, group_cols, prefix, name, price_col, volume_col, lag, labels):
    out = panel.copy()
    g = out.groupby(group_cols, sort=False)
    out[f"{prefix}_{labels[0]}_{name}평당가"] = g[price_col].shift(lag)
    out[f"{prefix}_{labels[0]}_{name}거래량"] = g[volume_col].shift(lag)
    for w, label in zip(ROLLING_WINDOWS, labels[1:], strict=True):
        out[f"{prefix}_{label}_{name}평당가"] = _roll(out, group_cols, price_col, lag, w, PRICE_MIN_MONTHS[w], "median")
        out[f"{prefix}_{label}_{name}거래량"] = _roll(out, group_cols, volume_col, lag, w, w, "sum")
    return out


def _mix(rent, group_cols, prefix, lag, labels, months):
    src = rent[rent["계약유형"].isin(["전세", "월세"]) & rent["거래월일자"].notna()].copy()
    src["월세건"] = src["계약유형"].eq("월세").astype(int)
    monthly = src.groupby(group_cols + ["거래월일자"]).agg(월월세=("월세건", "sum"), 월전체=("월세건", "size")).reset_index()
    panel = _panel(monthly, group_cols, ["월월세", "월전체"], months)
    g = panel.groupby(group_cols, sort=False)
    out = panel[group_cols + ["거래월일자"]].copy()
    prev_m, prev_t = g["월월세"].shift(lag), g["월전체"].shift(lag)
    out[f"{prefix}_{labels[0]}_월세거래량"] = prev_m
    out[f"{prefix}_{labels[0]}_월세비중"] = prev_m / prev_t.replace(0, np.nan)
    for w, label in zip(ROLLING_WINDOWS, labels[1:], strict=True):
        m = _roll(panel, group_cols, "월월세", lag, w, w, "sum")
        t = _roll(panel, group_cols, "월전체", lag, w, w, "sum")
        out[f"{prefix}_{label}_월세거래량"] = m
        out[f"{prefix}_{label}_월세비중"] = m / t.replace(0, np.nan)
    return out


def tables(rent, jeonse, sale_pool, until=None, lag: int = TRADE_LAG):
    """자치구 · 법정동 · 단지 × 월 표. until = 패널을 이어 줄 마지막 달(질의 달), 없으면 전월세 자료 마지막 달."""
    labels = [lag_label(lbl, lag) for lbl in _V1_LABELS]
    check_until(rent["거래월일자"].max(), until, lag, "전월세 실거래")
    check_until(sale_pool["거래월일자"].max(), until, lag, "매매 실거래")
    end = rent["거래월일자"].max() if until is None else max(rent["거래월일자"].max(), pd.Timestamp(until))
    rent_months = pd.date_range(rent["거래월일자"].min(), end, freq="MS")
    sale = sale_pool.astype({"법정동시군구코드": "string", "법정동": "string"})
    sale_months = pd.date_range(sale["거래월일자"].min(), end, freq="MS")

    def jeonse_level(keys, prefix):
        monthly = jeonse.groupby(keys + ["거래월일자"]).agg(월중위전세평당가=("전세평당가", "median"), 월전세거래량=("전세평당가", "size")).reset_index()
        return _lagged(_panel(monthly, keys, ["월전세거래량"], rent_months), keys, prefix, "전세", "월중위전세평당가", "월전세거래량", lag, labels)

    def sale_level(keys, trade_keys, prefix):
        monthly = (
            sale.groupby(trade_keys + ["거래월일자"])
            .agg(월중위매매평당가=("평당가", "median"), 월매매거래량=("평당가", "size"))
            .reset_index()
            .rename(columns=dict(zip(trade_keys, keys, strict=True)))
        )
        return _lagged(_panel(monthly, keys, ["월매매거래량"], sale_months), keys, prefix, "매매", "월중위매매평당가", "월매매거래량", lag, labels)

    gu = jeonse_level(["sggCd"], "자치구").merge(_mix(rent, ["sggCd"], "자치구", lag, labels, rent_months), on=["sggCd", "거래월일자"], how="outer")
    dong = jeonse_level(["sggCd", "umdNm"], "법정동").merge(
        _mix(rent, ["sggCd", "umdNm"], "법정동", lag, labels, rent_months), on=["sggCd", "umdNm", "거래월일자"], how="outer"
    )
    apt = jeonse_level(["aptSeq", "sggCd", "umdNm"], "단지")
    sale_gu = sale_level(["sggCd"], ["법정동시군구코드"], "자치구")
    sale_dong = sale_level(["sggCd", "umdNm"], ["법정동시군구코드", "법정동"], "법정동")
    gu = gu.merge(sale_gu[["sggCd", "거래월일자"] + [f"자치구_{lbl}_매매평당가" for lbl in labels]], on=["sggCd", "거래월일자"], how="left")
    dong = dong.merge(
        sale_dong[["sggCd", "umdNm", "거래월일자"] + [f"법정동_{lbl}_매매평당가" for lbl in labels]], on=["sggCd", "umdNm", "거래월일자"], how="left"
    )
    for lbl in labels:
        gu[f"자치구_{lbl}_전세가율"] = gu[f"자치구_{lbl}_전세평당가"] / gu[f"자치구_{lbl}_매매평당가"].replace(0, np.nan)
        dong[f"법정동_{lbl}_전세가율"] = dong[f"법정동_{lbl}_전세평당가"] / dong[f"법정동_{lbl}_매매평당가"].replace(0, np.nan)
    return gu, dong, apt


def compute(targets: pd.DataFrame, gu, dong, apt, lag: int = TRADE_LAG) -> pd.DataFrame:
    """targets: 법정동시군구코드 · 법정동 · 단지일련번호 · 거래월일자 (base.clean 형식 또는 서빙 질의 행).
    반환: targets와 같은 인덱스의 전세 · 월세 18열 (출처 3열은 ablation)."""
    labels = [lag_label(lbl, lag) for lbl in _V1_LABELS]
    t = pd.DataFrame(
        {
            "법정동시군구코드": targets["법정동시군구코드"].astype(str).str.zfill(5).astype("string"),
            "법정동": targets["법정동"].astype("string"),
            "단지일련번호": targets["단지일련번호"].astype("string"),
            "거래월일자": pd.to_datetime(targets["거래월일자"]).astype("datetime64[ns]"),
        }
    )
    keep = lambda d, p: [c for c in d.columns if c.startswith(p + "_")]  # noqa: E731
    t = t.merge(
        gu[["sggCd", "거래월일자"] + keep(gu, "자치구")].rename(columns={"sggCd": "법정동시군구코드"}),
        on=["법정동시군구코드", "거래월일자"],
        how="left",
        validate="many_to_one",
    )
    t = t.merge(
        dong[["sggCd", "umdNm", "거래월일자"] + keep(dong, "법정동")].rename(columns={"sggCd": "법정동시군구코드", "umdNm": "법정동"}),
        on=["법정동시군구코드", "법정동", "거래월일자"],
        how="left",
        validate="many_to_one",
    )
    t = t.merge(
        apt[["aptSeq", "sggCd", "umdNm", "거래월일자"] + keep(apt, "단지")].rename(
            columns={"aptSeq": "단지일련번호", "sggCd": "법정동시군구코드", "umdNm": "법정동"}
        ),
        on=["단지일련번호", "법정동시군구코드", "법정동", "거래월일자"],
        how="left",
        validate="many_to_one",
    )
    if len(t) != len(targets):
        raise ValueError("대상 행 수가 바뀜")
    out = pd.DataFrame(index=targets.index)
    for label, min_trades in zip(labels, [1, APT_MIN_TRADES, APT_MIN_TRADES], strict=True):
        apt_vol = t[f"단지_{label}_전세거래량"]
        apt_price = t[f"단지_{label}_전세평당가"].where(apt_vol >= min_trades)
        dong_price, gu_price = t[f"법정동_{label}_전세평당가"], t[f"자치구_{label}_전세평당가"]
        cols = {
            f"전세평당가_{label}": apt_price.combine_first(dong_price).combine_first(gu_price),
            f"전세거래량_{label}": (
                apt_vol.where(apt_price.notna()).combine_first(t[f"법정동_{label}_전세거래량"]).combine_first(t[f"자치구_{label}_전세거래량"])
            ),
            f"전세가율_{label}": t[f"법정동_{label}_전세가율"].combine_first(t[f"자치구_{label}_전세가율"]),
            f"전세피처출처_{label}": np.select(
                [apt_price.notna(), apt_price.isna() & dong_price.notna(), apt_price.isna() & dong_price.isna() & gu_price.notna()],
                ["단지", "법정동", "자치구"],
                default="결측",
            ),
            f"월세거래량_{label}": t[f"법정동_{label}_월세거래량"].combine_first(t[f"자치구_{label}_월세거래량"]),
            f"월세비중_{label}": t[f"법정동_{label}_월세비중"].combine_first(t[f"자치구_{label}_월세비중"]),
        }
        for k, v in cols.items():
            out[k] = v.set_axis(targets.index) if isinstance(v, pd.Series) else v
    return out


def region_month(gu: pd.DataFrame) -> pd.DataFrame:
    """v2_region_month용 구 × 월 15열 (노트북 셀 29): 자치구_확정* → 구_확정*, 매매평당가 제외. 키 = (sggCd, 거래월일자)."""
    cols = [c for c in gu.columns if c.startswith("자치구_확정") and not c.endswith("매매평당가")]
    return gu[["sggCd", "거래월일자"] + cols].rename(columns={c: c.replace("자치구_", "구_") for c in cols})
