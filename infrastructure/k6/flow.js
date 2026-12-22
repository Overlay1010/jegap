// 첫 화면 → 검색 → 단지 → 가격 비교 → 왜 이 가격 (유료 AI 호출 없음). 한 바퀴 = 요청 10개, 초당 1바퀴
// 사용: k6 run -e URL=http://127.0.0.1:8088 [-e DURATION=5m] flow.js — 한 IP에서 보내므로 요청 한도를 끄고(rateLimit.perMinute=0) 잰다
// 가격 비교 기록이 바퀴마다 1건 쌓인다 → PC 예행에서만 쓴다. 목표: docs/v4-design.md 3-4
import http from 'k6/http'
import { check } from 'k6'

const U = __ENV.URL, JSON_H = { headers: { 'content-type': 'application/json' } }
const READ = ['map', 'search', 'profile', 'fair-price', 'trades', 'flow', 'judgment']
const thresholds = { http_req_failed: ['rate==0'], checks: ['rate==1'], dropped_iterations: ['count==0'] }
for (const n of [...READ, 'page', 'why']) thresholds[`http_req_duration{name:${n}}`] = ['p(95)<=200']
export const options = {
  thresholds, summaryTrendStats: ['med', 'p(95)', 'max'],
  scenarios: { flow: { executor: 'constant-arrival-rate', rate: 1, timeUnit: '1s', duration: __ENV.DURATION || '5m', preAllocatedVUs: 10 } },
}

// 단지마다 다른 값을 부른다 (같은 것만 부르면 DB가 쉬워진다). 비교가 되는 단지만
export function setup() { return http.get(`${U}/api/map?kind=apartment`).json('complexes').filter((c) => c[11]).map((c) => [c[0], c[1], c[2], c[8]]) }

export default function (list) {
  const [id, name, gu, area] = list[Math.floor(Math.random() * list.length)]
  const get = (n, path) => { const r = http.get(U + path, { tags: { name: n }, headers: { 'accept-encoding': 'gzip' } }); check(r, { [`${n} 200`]: (x) => x.status === 200 }); return r }
  const post = (n, path, body) => { const r = http.post(U + path, JSON.stringify(body), { ...JSON_H, tags: { name: n } }); check(r, { [`${n} 200`]: (x) => x.status === 200 }); return r }
  const e = encodeURIComponent
  get('page', '/'); get('map', '/api/map?kind=apartment')
  get('search', `/api/complexes?q=${e(name.slice(0, 2))}`); get('search', `/api/complexes?q=${e(name)}`)
  get('profile', `/api/complexes/${e(id)}`)
  const fair = get('fair-price', `/api/complexes/${e(id)}/fair-price?area=${area}`)
  get('trades', `/api/complexes/${e(id)}/trades?area=${area}`); get('flow', `/api/regions/${e(gu)}/flow`)
  const f = fair.json('floors').find((x) => x.judgeable)
  if (!f) return
  post('judgment', '/api/judgments', { complex_id: id, area, floor: f.floor, asking_price: f.fair_price, session_id: 'k6-load-test-00' })
  const why = post('why', '/api/ai/answer', { complex_id: id, area, floor: f.floor, question: 'why_price' })
  check(why, { '왜 이 가격에 글이 있음': (x) => !!x.json('text') })
}
