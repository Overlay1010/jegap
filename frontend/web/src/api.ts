// analysis API (설계 3-3) 클라이언트. 화면은 계산하지 않는다 — 판정 · 범위 · 참고용은 모두 응답 그대로 (6-1).

import type { Area, HouseType } from './route.ts'

export type Meta = { version: string; base_date: string; confirmed_month: string }

export type ComplexItem = {
  complex_id: string; name: string; gu: string; dong: string; address_road: string | null
  households: number | null; built_year: number | null; kind: HouseType   // 오피스텔은 households = 실 수
  area?: Area   // 지역을 나누기 전 서버는 주지 않는다 = 서울
}

export type Complex = ComplexItem & {
  address_jibun: string | null; top_floor: number | null; tags: string; rebuild_stage: string; main_complex: boolean
  station_exit_m: number | null; elementary_school: string | null; elementary_m: number | null
  assigned_school: string | null; assigned_school_m: number | null; school_zone_date: string | null  // 배정 초등학교 (학구도)
  linked_schools?: string[]   // 배정 학교 가운데 눌러서 볼 수 있는 것 (이 지역 학교 표에 있는 학교)
  parking_per_household: number | null   // 모르면 null ('없음'이 아니다)
}

export type Similar = ComplexItem & { scope: string; rank: number; tags: string }

export type Profile = Meta & { complex: Complex; areas: number[]; supply: Record<number, number>; default_area: number | null; similar: { same_gu: Similar[]; seoul: Similar[] } }

export type FloorRow = {
  floor: number; fair_price: number; range_low: number; range_high: number; judgeable: boolean; reference_reason: string
}

// area_m2 = 평형(반올림 ㎡), 값은 대표 면적 행. total = 대표 면적 층별 예상 거래가 가운데 값(만원), value = 3.3㎡당 (지도 · 목록과 같은 값)
export type FairPrice = Meta & { area_m2: number; area_exact: number; total: number; value: number; floors: FloorRow[] }

export type Trade = {
  contract_date: string; floor: number; building: string | null; price: number; trade_type: string | null
  registered: boolean; after_base_date: boolean; not_in_model: boolean
}

export type Trades = Meta & { trades: Trade[]; cancelled_count: number }

export type FlowWeek = {
  week: string; published: string; sale_4w_pct: number; jeonse_4w_pct: number | null; rank_4w: number; rank_of?: number; top_rising: boolean   // rank_of = 그 지역에서 순위를 센 곳 수
  region: string; sale_supply_demand: number | null
}

export type PolicyEvent = { event_id: string; announce_date: string; effective_date: string | null; name: string; category: string | null; source_url: string | null }

export type Flow = Meta & { gu: string; weeks: FlowWeek[]; policy_events: PolicyEvent[] }

export type Judgment = Meta & {
  judgment: string; reference_reason: string; fair_price: number; range_low: number; range_high: number
  asking_price: number; diff_pct: number
  bar: { range_start: number; range_end: number; mark: number; beyond: boolean }
  explain: null | {
    last_price: number; last_floor: number; last_contract_date: string; index_change_pct: number | null   // 오피스텔은 지수 보정이 없어 null
    index_region?: string | null   // 자기 지수가 없어 대신 쓴 시도 이름
    adjusted_price: number; model_adjust_pct: number
  }
}

// 지도 · 목록 (/api/map, 설계 5-1). 단지 행은 배열로 오고 여기서 이름 붙은 객체로 바꾼다
export type MapComplex = {
  id: string; name: string; gu: string; dong: string; lat: number; lon: number; households: number | null; builtYear: number | null
  area: number; total: number; value: number; judgeable: boolean
}
export type GuStat = { gu: string; value: number; n: number; sale_4w_pct: number | null }
export type DongStat = { code: string; gu: string; dong: string; value: number; n: number }
export type MapData = Meta & {
  kind: HouseType; area?: Area; breaks: { gu: number[]; dong: number[]; complex: number[] }; gu: GuStat[]; dong: DongStat[]; complexes: MapComplex[]
}
// 고르지 않은 지역의 말풍선과 지역 단추 (/api/map/summary). 공개된 지역만 온다
export type Summary = {
  kind: HouseType; areas: { area: Area; value: number; n: number; base_date: string }[]
  cities: { area: Area; city: string; value: number; n: number }[]; gu: { area: Area; gu: string; value: number; n: number }[]
}
type MapRow = [string, string, string, string, number, number, number | null, number | null, number, number, number, boolean]
export type RegionHit = { gu: string; dong: string | null; area?: Area; city?: boolean }
export type SchoolHit = { name: string; lat: number; lon: number; area?: Area }
export type SearchResult = { items: ComplexItem[]; regions: RegionHit[]; schools: SchoolHit[] }
export type SchoolComplexes = Meta & { school: SchoolHit; zone_date: string | null; complex_ids: string[] }

// ai-service (docs/ai-design.md 5장). 대체 응답도 HTTP 200
export type AiChip = { label: string; value: string; target: 'fair' | 'trades' | 'flow' | 'similar' | 'school' }
// answer_id · prompt_version은 AI가 쓴 답에만 있다 (why_price · newlywed는 서버 문장)
export type AiAnswer = { answer_id?: number; text: string; chips: AiChip[]; cached: boolean; prompt_version?: string; version: string; base_date: string }
export type AskReply = { text: string; left: number; version: string; base_date: string } | { fallback: 'limit' | 'session_limit' | 'check_failed' | 'error'; left: number }
export type AiFallback = { fallback: 'limit' | 'check_failed' | 'error' }
export type CommuteStep = { mode: 'walk'; minutes: number } | { mode: 'subway' | 'bus'; minutes: number; line: string; start: string | null; end: string | null; stops: number | null; exit: string | null }
export type Commute = { place_name: string; address: string; minutes: number; transfers: number; walk_minutes: number; lines: string[]; steps?: CommuteStep[] }
export type CommuteFallback = { fallback: 'not_found' | 'no_route' | 'limit' | 'error'; message?: string }
export type AiQuestion = 'why_price' | 'newlywed'

export function toMapComplex(r: MapRow): MapComplex {
  const [id, name, gu, dong, lat, lon, households, builtYear, area, total, value, judgeable] = r
  return { id, name, gu, dong, lat, lon, households, builtYear, area, total, value, judgeable }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init)
  if (!res.ok) throw new Error(`${res.status}`)
  return res.json() as Promise<T>
}

const enc = encodeURIComponent

// 세션 임의 id: 탭 단위 무작위 값, 쿠키 아님 (6-6 ④)
const SESSION = (() => {
  const k = 'jegap_session'
  let v = sessionStorage.getItem(k)
  if (!v) { v = crypto.randomUUID(); sessionStorage.setItem(k, v) }
  return v
})()

export const api = {
  meta: () => call<Meta>('/api/meta'),
  search: (q: string, area?: Area) => call<SearchResult>(`/api/complexes?q=${enc(q)}${area ? `&area=${area}` : ''}`),   // area가 있으면 세 지역에서 찾고 그 지역을 먼저
  summary: (kind: HouseType) => call<Summary>(`/api/map/summary?kind=${kind}`),
  map: async (kind: HouseType, area: Area) => {
    const m = await call<Omit<MapData, 'complexes'> & { complexes: MapRow[] }>(`/api/map?kind=${kind}&area=${area}`)
    return { ...m, complexes: m.complexes.map(toMapComplex) } as MapData
  },
  school: (name: string, area: Area) => call<SchoolComplexes>(`/api/schools/${enc(name)}/complexes?area=${area}`),
  profile: (id: string) => call<Profile>(`/api/complexes/${enc(id)}`),
  fairPrice: (id: string, area: number) => call<FairPrice>(`/api/complexes/${enc(id)}/fair-price?area=${area}`),
  trades: (id: string, area: number) => call<Trades>(`/api/complexes/${enc(id)}/trades?area=${area}&limit=5`),
  flow: (gu: string, area: Area) => call<Flow>(`/api/regions/${enc(gu)}/flow?weeks=1&area=${area}`),
  judge: (body: { complex_id: string; area: number; floor: number; asking_price: number }) =>
    call<Judgment>('/api/judgments', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...body, session_id: SESSION }) }),
  ai: {
    answer: (body: { complex_id: string; area: number; floor?: number; asking_price?: number; question: AiQuestion }) => post<AiAnswer | AiFallback>('/api/ai/answer', body),
    ask: (body: { complex_id: string; area: number; floor?: number; question: string; history: { q: string; a: string }[] }) =>
      post<AskReply>('/api/ai/ask', { ...body, session_id: SESSION }),
    commute: (body: { complex_id: string; place: string }) => post<Commute | CommuteFallback>('/api/ai/commute', body),
    feedback: (body: { answer_id: number; vote: 1 | -1 }) => post<{ ok: true }>('/api/ai/feedback', body),
  },
}

function post<T>(path: string, body: unknown): Promise<T> {
  return call<T>(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
}
