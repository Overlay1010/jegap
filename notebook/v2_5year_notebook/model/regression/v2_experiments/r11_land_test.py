# 29. 세대당 대지면적 시험 — 사전 등록 r11_newcx_plan.md 29 (2026-12-10, 결과 전에 고정)
# - 설정 = 보완 5(r11_method_test.py) 그대로: 시간 fold f0a · f0b · f1 · f2 + 단지 홀드아웃 h1 ~ h3, 시드 42 · 43 · 44, 중개거래, Test 미사용
# - 기준선도 같은 코드로 다시 돌린다 (신규 단지 구간 MAPE가 예전 CSV에 없음). 신규 = 그 fold 학습 데이터에 거래가 없던 단지
# 실행: python r11_land_test.py   (결과 CSV에 이어 쓰기, 1회 학습 약 1분 × 42회)
import os, sys, json, time
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'r11_base.py'), encoding='utf-8').read())
from lightgbm import LGBMRegressor
P = json.load(open(S + 'r11_best_params_idx.json', encoding='utf-8'))
SEEDS = [42, 43, 44]
broker = t['거래유형'].eq('중개거래').to_numpy()
f = pd.read_parquet(S + 'land_feat.parquet')
NEW = ['세대당_대지면적']
X = X.join(t[['transaction_id']].merge(f, on='transaction_id', how='left', validate='one_to_one')[NEW].set_axis(X.index))
CFGS = {'현재 11': FEATS, '+ 세대당 대지면적': FEATS + NEW}
cx = t['단지일련번호'].to_numpy()
age = (t['계약일자'].dt.year - t['사용승인연도']).to_numpy()


def time_fold(start, end):
    return (tr & (mon < start)).to_numpy(), (tr & (mon >= start) & (mon < end)).to_numpy()


TIME = {'f0a': time_fold('2024-01-01', '2024-07-01'), 'f0b': time_fold('2024-07-01', '2025-01-01'), 'f1': FOLDS['f1'], 'f2': FOLDS['f2']}
EVALS = {**TIME, **{k: (trh, evh) for k, (trh, evh, _) in HOLD.items()}}

out_path = S + 'r11_land_test.csv'
done = pd.read_csv(out_path) if os.path.exists(out_path) else pd.DataFrame(columns=['평가', '구성', '시드'])
rows = done.to_dict('records'); have = {(r['평가'], r['구성'], r['시드']) for r in rows}
for seed in SEEDS:
    for ev, (trm, evm) in EVALS.items():
        evb = evm & broker
        newm = ~np.isin(cx, np.unique(cx[trm]))
        seg = {'신규': newm[evb], '100세대 미만': (t['세대수'] < 100).to_numpy()[evb], '준공 30년+': (age >= 30)[evb]}
        for cfg, cols in CFGS.items():
            if (ev, cfg, seed) in have: continue
            st = time.time()
            m = LGBMRegressor(**P['lgb'], n_estimators=P['best_iteration'], learning_rate=P['learning_rate'], subsample_freq=1, random_state=seed, n_jobs=8, verbose=-1)
            a = ape(evb, m.fit(X.loc[trm, cols], y[trm]).predict(X.loc[evb, cols]))
            row = {'평가': ev, '구성': cfg, '시드': seed, 'MAPE': a.mean(), 'n': int(evb.sum())}
            for sname, sm in seg.items():
                row[f'{sname} MAPE'] = a[sm].mean() if sm.any() else np.nan; row[f'{sname} n'] = int(sm.sum())
                row[f'{sname} 20%초과'] = (a[sm] > 20).mean() * 100 if sm.any() else np.nan
            row['초'] = round(time.time() - st)
            rows.append(row); print(row, flush=True); pd.DataFrame(rows).to_csv(out_path, index=False, encoding='utf-8-sig')

d = pd.DataFrame(rows)
pd.set_option('display.width', 220)
for col in ['MAPE', '신규 MAPE', '신규 n', '100세대 미만 MAPE', '준공 30년+ MAPE']:
    print(f'\n[{col}] 시드 평균'); print(d.pivot_table(index='구성', columns='평가', values=col).round(3).to_string())
b = d[d['구성'].eq('현재 11')].set_index(['평가', '시드']); c = d[d['구성'].eq('+ 세대당 대지면적')].set_index(['평가', '시드'])
imp_new = (b['신규 MAPE'] - c['신규 MAPE']).rename('개선'); imp_all = b['MAPE'] - c['MAPE']
tn = imp_new[imp_new.index.get_level_values(0).isin(TIME)]; ta = imp_all[imp_all.index.get_level_values(0).isin(TIME)]
by_seed = tn.groupby(level=1).mean(); by_fold = tn.groupby(level=0).mean()
spread = (c['신규 MAPE'][c.index.get_level_values(0).isin(TIME)].groupby(level=1).mean()).pipe(lambda s: s.max() - s.min())
ho = imp_all[imp_all.index.get_level_values(0).str.startswith('h')].mean()
ok = {'(1) 신규 평균 개선 ≥ 1.0%p · 시드 차이 2배': tn.mean() >= 1.0 and tn.mean() >= 2 * spread,
      '(2) fold 모두 신규 안 나빠짐': (by_fold >= 0).all(), '(3) 시드 모두 신규 개선': (by_seed > 0).all(),
      '(4) 전체 MAPE 악화 ≤ 0.02%p': ta.mean() >= -0.02, '(5) 단지 홀드아웃 안 나빠짐': ho >= 0}
print(f'\n신규 개선 평균 {tn.mean():+.3f}%p (시드 차이 {spread:.3f}) · fold별 {by_fold.round(3).to_dict()} · 시드별 {by_seed.round(3).to_dict()}')
print(f'전체 MAPE 개선 시간 fold 평균 {ta.mean():+.3f}%p · 단지 홀드아웃 평균 {ho:+.3f}%p')
for k, v in ok.items(): print(k, 'O' if v else 'X')
print('→', '채택' if all(ok.values()) else '불채택')
