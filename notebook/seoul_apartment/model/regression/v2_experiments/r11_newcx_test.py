# 28. 신규 단지 개선 시험 — 사전 등록은 r11_newcx_plan.md (2026-12-10, 결과 전에 고정)
# - 대상: 5년 매달 재학습 OOF(models/regression/v2/oof_predictions.parquet)의 신규 단지 중개거래
# - 후보 1: 지금 예측 p는 그대로, 신규 행의 잔차 r = y - p를 작은 LightGBM으로 학습해 더함 (fold 시작 m-2월까지의 신규 행으로 학습)
# - 후보 2 (비교용 규칙): p와 log(이웃 단지 시세 보정가)를 반반
#   사전 등록은 "공시가격 × 이웃 (거래가 ÷ 공시) 중앙값"이었으나, 이웃 공시 비율이 계산된 파일이 없어 보완 3의 이웃 시세 보정가(nb_feat)로 바꿈 — 비교용이라 채택 판단에는 안 씀
# - 이웃 시세 보정가 = 같은 구에서 좌표 · 사용승인연도 · 세대수가 가까운 단지 10곳의 [계약일-395, 계약일-30) 거래 평당가를 구 주간 지수로 계약일까지 보정한 중위수 × 전용면적 (r11_nb_build.py, 시점 규칙 확인된 파일)
import os, sys, json
import numpy as np, pandas as pd, lightgbm as lgb
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
S = Path(os.path.dirname(os.path.abspath(__file__)))
ROOT = S.parents[4]
OUT = S / 'r11_newcx_test.csv'

o = pd.read_parquet(ROOT / 'models/regression/v2/oof_predictions.parquet')
o.columns = ['transaction_id', 'month', 'p', 'y', 'kind', 'ttype', 'r', 'band', 'ape']
o = o[(o.ttype == '중개거래') & (o.kind == '신규')].copy()
t = pd.read_parquet(ROOT / 'data/v2_5year_seoul/processed/v2_trade.parquet',
                    columns=['transaction_id', '계약일자', '전용면적', '층', '공시_m2당_단지', '공시기반_추정가', '사용승인연도', '세대수', '재건축_단계'])
nb = pd.read_parquet(S / 'nb_feat.parquet')
nb = nb[['transaction_id'] + [c for c in nb.columns if c.startswith('유사_')]]
d = o.merge(t, on='transaction_id', how='left').merge(nb, on='transaction_id', how='left')
assert len(d) == len(o)
nbp = [c for c in nb.columns if '시세보정가' in c][0]; nbn = [c for c in nb.columns if '창내거래수' in c][0]

# Feature (모두 거래 시점에 알 수 있는 값: 공시는 06 규칙 그대로, 이웃은 계약일 30일 전까지 거래)
d['gap_nb'] = np.log(d[nbp]) - d.p                  # 이웃 시세 대비 지금 예측
d['gap_official'] = np.log(d['공시기반_추정가']) - d.p   # 공시 기반 추정가 대비 지금 예측
d['official_vs_nb'] = np.log(d['공시기반_추정가']) - np.log(d[nbp])
d['age'] = d['계약일자'].dt.year - d['사용승인연도']
d['log_hh'] = np.log1p(d['세대수'])
d['nb_n'] = d[nbn]
d['rebuild'] = d['재건축_단계'].astype('category')
FEATS = ['gap_nb', 'gap_official', 'official_vs_nb', 'age', 'log_hh', 'nb_n', '층', '전용면적', '공시_m2당_단지', 'rebuild']
PARAMS = dict(objective='regression', learning_rate=0.05, num_leaves=15, min_data_in_leaf=30, feature_fraction=0.8,
              bagging_fraction=0.8, bagging_freq=1, lambda_l2=1.0, verbose=-1, num_threads=4)
N_TREES = 300   # 고정 (평가 구간으로 조기 종료하지 않음)

FOLDS = {'f2024H1': ('2024-01', '2024-06'), 'f2024H2': ('2024-07', '2024-12'), 'f2025H1': ('2025-01', '2025-06'),
         'f2025H2': ('2025-07', '2025-12'), 'holdout2026H1': ('2026-01', '2026-06')}
SEEDS = [42, 43, 44]


def stats(ev, logp):
    ape = np.abs(np.exp(logp - ev.y.to_numpy()) - 1) * 100
    return dict(n=len(ev), mape=ape.mean(), median=np.median(ape), over20=(ape > 20).mean() * 100)


rows = []
for fold, (a, b) in FOLDS.items():
    start, end = pd.Period(a, 'M'), pd.Period(b, 'M')
    ev = d[(d.month >= start) & (d.month <= end)]
    tr = d[d.month <= start - 2]                       # fold 첫 달 기준 m-2월까지 확정된 신규 거래
    rows.append(dict(fold=fold, cand='base', seed=0, train_n=0, **stats(ev, ev.p.to_numpy())))
    rule = np.where(ev[nbp].notna(), 0.5 * ev.p + 0.5 * np.log(ev[nbp]), ev.p)
    rows.append(dict(fold=fold, cand='rule_nb_half', seed=0, train_n=0, **stats(ev, rule)))
    for s in SEEDS:
        m = lgb.train({**PARAMS, 'seed': s}, lgb.Dataset(tr[FEATS], tr.y - tr.p, categorical_feature=['rebuild']), N_TREES)
        rows.append(dict(fold=fold, cand='resid_lgb', seed=s, train_n=len(tr), **stats(ev, ev.p.to_numpy() + m.predict(ev[FEATS]))))
    print(fold, 'eval', len(ev), 'train', len(tr), flush=True)

res = pd.DataFrame(rows)
res.to_csv(OUT, index=False, encoding='utf-8-sig')
pd.set_option('display.width', 200)
print(res.round(3).to_string(index=False))

# 사전 등록 기준 판정
sel = [f for f in FOLDS if f.startswith('f')]
base = res[res.cand == 'base'].set_index('fold')
r1 = res[res.cand == 'resid_lgb']
by_seed = r1[r1.fold.isin(sel)].groupby('seed').mape.mean()
spread = by_seed.max() - by_seed.min()
gain = base.loc[sel, 'mape'].mean() - by_seed.mean()
fold_ok = all((r1[r1.fold == f].mape <= base.loc[f, 'mape']).all() for f in sel)
seed_ok = all(base.loc[sel, 'mape'].mean() - v >= 0 for v in by_seed)
hold = r1[r1.fold == 'holdout2026H1']
hold_ok = (hold.mape <= base.loc['holdout2026H1', 'mape']).all()
over_ok = all((r1[r1.fold == f].over20 <= base.loc[f, 'over20']).all() for f in sel)
verdict = dict(fold_mean_base=base.loc[sel, 'mape'].mean(), fold_mean_cand=by_seed.mean(), gain_pp=gain, seed_spread_pp=spread,
               gain_ge_1pp=gain >= 1.0, gain_ge_2x_spread=gain >= 2 * spread, all_folds_not_worse=fold_ok, all_seeds_improve=seed_ok,
               holdout_not_worse=bool(hold_ok), over20_not_up=over_ok)
verdict['adopt'] = all(verdict[k] for k in ['gain_ge_1pp', 'gain_ge_2x_spread', 'all_folds_not_worse', 'all_seeds_improve', 'holdout_not_worse', 'over20_not_up'])
print(json.dumps({k: (round(v, 3) if isinstance(v, float) else bool(v)) for k, v in verdict.items()}, ensure_ascii=False, indent=1))
