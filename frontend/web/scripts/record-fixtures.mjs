// 브라우저 테스트용 API 응답 녹화 (로컬 서빙 DB가 있는 PC에서 한 번): node scripts/record-fixtures.mjs [API 주소]
// CI는 이 파일들로 /api/** 를 대신한다 — DB · 키 없이 돈다. 판이 바뀌어 화면이 달라지면 다시 녹화
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const api = process.argv[2] ?? 'http://127.0.0.1:8000'
const out = join(dirname(fileURLToPath(import.meta.url)), '..', 'e2e', 'fixtures')
mkdirSync(out, { recursive: true })
const get = async (path) => { const r = await fetch(api + path); if (!r.ok) throw new Error(`${path} ${r.status}`); return r.json() }
const save = (name, body) => writeFileSync(join(out, `${name}.json`), JSON.stringify(body))

const map = await get('/api/map?kind=apartment')
const helio = map.complexes.find((c) => c[1] === '헬리오시티')[0]
const prof = await get(`/api/complexes/${helio}`)
const area = prof.default_area
const fair = await get(`/api/complexes/${helio}/fair-price?area=${area}`)
const floor = fair.floors.find((f) => f.floor === 12).floor
const judge = await (await fetch(api + '/api/judgments', { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ complex_id: helio, area, floor, asking_price: 280000, session_id: 'pytest' }) })).json()   // pytest 세션 = 테스트 뒷정리 대상
const school = await get(`/api/schools/${encodeURIComponent('서울잠실초등학교')}/complexes`)
save('meta', await get('/api/meta'))
// 크기를 줄여 저장 (저장소에 커밋): 송파구 단지 + 학교 배정 단지만. 구 · 동 값 · 경계는 전체 그대로
const keep = new Set(school.complex_ids)
save('map', { ...map, complexes: map.complexes.filter((c) => c[2] === '송파구' || keep.has(c[0])) })
for (const q of ['송파', '송파구', '헬리오', '헬리오시티', '잠실초']) save(`search-${q}`, await get(`/api/complexes?q=${encodeURIComponent(q)}`))
save('profile', prof)
save('fair', fair)
save('trades', await get(`/api/complexes/${helio}/trades?area=${area}&limit=5`))
save('flow', await get(`/api/regions/${encodeURIComponent('송파구')}/flow?weeks=1`))
save('judge', judge)
save('school', school)
save('ids', { helio, area, floor })
console.log('녹화', { helio, area, floor, complexes: map.complexes.length })
