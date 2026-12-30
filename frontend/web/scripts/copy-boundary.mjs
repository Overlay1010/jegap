// 구 · 동 경계(커밋된 data/external/boundary)를 정적 파일로 복사 — 판과 상관없는 고정 파일 (설계 3-3)
import { copyFileSync, mkdirSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const src = join(here, '..', '..', '..', 'data', 'external', 'boundary')
const out = join(here, '..', 'public', 'boundary')
mkdirSync(out, { recursive: true })
for (const area of ['seoul', 'gyeonggi', 'incheon']) for (const f of [`${area}_gu.geojson`, `${area}_dong.geojson`]) copyFileSync(join(src, f), join(out, f))   // 없으면 실패 (조용히 빈 지도가 되지 않게)
