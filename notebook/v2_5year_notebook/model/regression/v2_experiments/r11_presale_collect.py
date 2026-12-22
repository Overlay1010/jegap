# 30 준비: 국토부 아파트 분양권전매 실거래 (data.go.kr, 2026-12-10 승인) 서울 2021-07 ~ 2026-10 수집
# → data/snapshots/presale/<구>_<월>.parquet (gitignore). 있으면 건너뜀. 파이프라인 molit.fetch_month 그대로 사용
import sys, time
from pathlib import Path
import pandas as pd
sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[5]
sys.path[:0] = [str(ROOT / 'backend/pipeline'), str(ROOT / 'packages/apt-core/src')]
from jegap_pipeline.collect import key
from jegap_pipeline.collect.molit import fetch_month
from apt_core.features.base import SEOUL_GU
URL = 'https://apis.data.go.kr/1613000/RTMSDataSvcSilvTrade/getRTMSDataSvcSilvTrade'
OUT = ROOT / 'data/snapshots/presale'; OUT.mkdir(parents=True, exist_ok=True)
k = key('DATA_GO_KR_API_KEY'); n = 0; fail = []
for ym in [p.strftime('%Y%m') for p in pd.period_range('2021-07', '2026-10', freq='M')]:
    for lawd in SEOUL_GU:
        f = OUT / f'{lawd}_{ym}.parquet'
        if f.exists(): continue
        try:
            rows = fetch_month(URL, k, lawd, ym)
        except Exception as e:
            fail.append((lawd, ym, str(e).replace(k, '<KEY>')[:120])); continue
        pd.DataFrame(rows).astype(str).to_parquet(f, index=False); n += len(rows); time.sleep(0.1)
    print(ym, '누적 행', n, '실패', len(fail), flush=True)
print('실패', fail[:5])
