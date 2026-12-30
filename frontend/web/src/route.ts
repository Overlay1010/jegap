// 화면 주소 (해시). 설계 docs/web-design.md 3-3: #/ · #/region/{구}[/{동}] · #/school/{학교명} · #/c/{id}?area=&floor= · #/privacy
// 주택 유형은 첫 화면 · 지역 주소에만 ?kind=officetel (없으면 아파트). 건물 주소는 건물의 유형을 따른다 (계획 2026-12-20-officetel-service Task 7)
// 지역은 첫 화면 · 지역 · 학교 주소에만 ?area=gyeonggi | incheon (없으면 서울, 2026-12-29). 단지 주소의 area는 평형이다
// 옛 판정 주소 #/c/{id}/judge?… 는 같은 단지 패널로 읽는다 (4-5). DOM을 쓰지 않는다 (node --test)

export type HouseType = 'apartment' | 'officetel'
export type Area = 'seoul' | 'gyeonggi' | 'incheon'
type Typed = { type?: 'officetel' }   // 아파트면 칸이 없다
type Placed = { area?: 'gyeonggi' | 'incheon' }   // 서울이면 칸이 없다
export type Route =
  | ({ kind: 'home' } & Typed & Placed)
  | ({ kind: 'region'; gu: string; dong: string | undefined } & Typed & Placed)
  | ({ kind: 'school'; name: string } & Placed)
  | { kind: 'complex'; id: string; area: number | undefined; floor: number | undefined }
  | { kind: 'privacy' }

const dec = (s: string) => decodeURIComponent(s)
const enc = encodeURIComponent

export const placed = (a: Area | undefined): Placed => (a === 'gyeonggi' || a === 'incheon' ? { area: a } : {})
export const typedAs = (t: HouseType): Typed => (t === 'officetel' ? { type: t } : {})

export function parse(hash: string): Route {
  const [path, query = ''] = hash.replace(/^#/, '').split('?')
  const parts = path.split('/').filter(Boolean)
  const p = new URLSearchParams(query)
  const num = (k: string) => (p.get(k) ? Number(p.get(k)) : undefined)
  const typed = p.get('kind') === 'officetel' ? { type: 'officetel' as const } : {}
  const at = placed(p.get('area') as Area)
  if (parts[0] === 'c' && parts[1] && (parts.length === 2 || (parts.length === 3 && parts[2] === 'judge')))
    return { kind: 'complex', id: dec(parts[1]), area: num('area'), floor: num('floor') }
  if (parts[0] === 'region' && parts[1] && parts.length <= 3) return { kind: 'region', gu: dec(parts[1]), dong: parts[2] ? dec(parts[2]) : undefined, ...typed, ...at }
  if (parts[0] === 'school' && parts[1] && parts.length === 2) return { kind: 'school', name: dec(parts[1]), ...at }
  if (parts[0] === 'privacy' && parts.length === 1) return { kind: 'privacy' }
  return { kind: 'home', ...typed, ...at }
}

const tail = (r: Typed & Placed) => {
  const s = new URLSearchParams({ ...(r.type ? { kind: r.type } : {}), ...(r.area ? { area: r.area } : {}) }).toString()
  return s ? `?${s}` : ''
}

export function href(r: Route): string {
  switch (r.kind) {
    case 'home': return `#/${tail(r)}`
    case 'privacy': return '#/privacy'
    case 'school': return `#/school/${enc(r.name)}${tail(r)}`
    case 'region': return `#/region/${enc(r.gu)}${r.dong ? `/${enc(r.dong)}` : ''}${tail(r)}`
    case 'complex': {
      const q = new URLSearchParams()
      if (r.area != null) q.set('area', String(r.area))
      if (r.floor != null) q.set('floor', String(r.floor))
      const s = q.toString()
      return `#/c/${enc(r.id)}${s ? `?${s}` : ''}`
    }
  }
}
