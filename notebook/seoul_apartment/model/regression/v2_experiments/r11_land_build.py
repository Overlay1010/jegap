# 29. 세대당 대지면적 Feature 만들기 (사전 등록: r11_newcx_plan.md 29) → land_feat.parquet (커밋 안 함)
import os, sys
import numpy as np, pandas as pd
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
S = Path(os.path.dirname(os.path.abspath(__file__))); ROOT = S.parents[4]
ext = ROOT / 'data/external'
def lot(d): return d['sigunguCd'].astype(str) + d['bjdongCd'].astype(str) + d['bun'].astype(str).str.zfill(4) + d['ji'].astype(str).str.zfill(4)
ti = pd.read_parquet(ext / 'building_register_apt_seoul_20261022.parquet'); rc = pd.read_parquet(ext / 'building_register_recap_seoul_20261022.parquet')
ti['lot'], rc['lot'] = lot(ti), lot(rc)
ti['pa'] = pd.to_numeric(ti['platArea'], errors='coerce'); rc['pa'] = pd.to_numeric(rc['platArea'], errors='coerce')
area = rc[rc.pa > 0].groupby('lot').pa.max().combine_first(ti[ti.pa > 0].groupby('lot').pa.max())
t = pd.read_parquet(ROOT / 'data/v2_5year_seoul/processed/v2_trade.parquet', columns=['transaction_id', '단지일련번호', '세대수'])
# 단지 → 지번: 국토부 원본에서 단지마다 첫 행 (apt-core complexes_of와 같은 규칙, v2_trade에는 지번 코드가 없음)
k = pd.read_parquet(ROOT / 'data/v2_5year_seoul/processed/apt_trade_raw.parquet',
                    columns=['단지일련번호', '법정동시군구코드', '법정동읍면동코드', '법정동본번코드', '법정동부번코드'])
k['단지일련번호'] = k['단지일련번호'].astype(str)
k['lot'] = (k['법정동시군구코드'].astype(str).str.zfill(5) + k['법정동읍면동코드'].astype(str).str.zfill(5)
            + pd.to_numeric(k['법정동본번코드']).astype(int).astype(str).str.zfill(4) + pd.to_numeric(k['법정동부번코드']).astype(int).astype(str).str.zfill(4))
cx_lot = k.drop_duplicates('단지일련번호').set_index('단지일련번호').lot
t['단지일련번호'] = t['단지일련번호'].astype(str)
t['대지면적'] = t['단지일련번호'].map(cx_lot).map(area)
t['세대당_대지면적'] = t['대지면적'] / t['세대수']
t.loc[~t['세대당_대지면적'].between(5, 200), '세대당_대지면적'] = np.nan
print('결측', round(t['세대당_대지면적'].isna().mean() * 100, 1), '%  분포', t['세대당_대지면적'].describe().round(1).to_dict())
t[['transaction_id', '세대당_대지면적']].to_parquet(S / 'land_feat.parquet', index=False)
