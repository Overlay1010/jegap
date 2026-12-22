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

// 오피스텔 (계획 2026-12-20-officetel-service Task 7): 송파구에서 호수가 가장 많은, 첫 평형이 비교되는 건물
const omap = await get('/api/map?kind=officetel')
const otel = omap.complexes.filter((c) => c[2] === '송파구' && c[11]).sort((x, y) => (y[6] ?? 0) - (x[6] ?? 0))[0]
const oprof = await get(`/api/complexes/${otel[0]}`)
const oarea = oprof.default_area
const ofair = await get(`/api/complexes/${otel[0]}/fair-price?area=${oarea}`)
const ofloor = ofair.floors.find((f) => f.judgeable).floor
const ojudge = await (await fetch(api + '/api/judgments', { method: 'POST', headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ complex_id: otel[0], area: oarea, floor: ofloor, asking_price: ofair.floors.find((f) => f.floor === ofloor).fair_price, session_id: 'pytest' }) })).json()
save('o-map', { ...omap, complexes: omap.complexes.filter((c) => c[2] === '송파구') })
save('o-profile', oprof)
save('o-fair', ofair)
save('o-trades', await get(`/api/complexes/${otel[0]}/trades?area=${oarea}&limit=5`))
save('o-judge', ojudge)
save('o-meta', await get('/api/meta?kind=officetel'))
save(`search-${oprof.complex.name}`, await get(`/api/complexes?q=${encodeURIComponent(oprof.complex.name)}`))
save('o-ids', { id: otel[0], name: oprof.complex.name, area: oarea, floor: ofloor })
console.log('녹화', { helio, area, floor, complexes: map.complexes.length, officetel: otel[1], buildings: omap.complexes.length })
