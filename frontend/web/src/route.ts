// 화면 주소 (해시). 설계 docs/web-design.md 3-3: #/ · #/region/{구}[/{동}] · #/school/{학교명} · #/c/{id}?area=&floor= · #/privacy
// 옛 판정 주소 #/c/{id}/judge?… 는 같은 단지 패널로 읽는다 (4-5). DOM을 쓰지 않는다 (node --test)

export type Route =
  | { kind: 'home' }
  | { kind: 'region'; gu: string; dong: string | undefined }
  | { kind: 'school'; name: string }
  | { kind: 'complex'; id: string; area: number | undefined; floor: number | undefined }
  | { kind: 'privacy' }

const dec = (s: string) => decodeURIComponent(s)
const enc = encodeURIComponent

export function parse(hash: string): Route {
  const [path, query = ''] = hash.replace(/^#/, '').split('?')
  const parts = path.split('/').filter(Boolean)
  const p = new URLSearchParams(query)
  const num = (k: string) => (p.get(k) ? Number(p.get(k)) : undefined)
  if (parts[0] === 'c' && parts[1] && (parts.length === 2 || (parts.length === 3 && parts[2] === 'judge')))
    return { kind: 'complex', id: dec(parts[1]), area: num('area'), floor: num('floor') }
  if (parts[0] === 'region' && parts[1] && parts.length <= 3) return { kind: 'region', gu: dec(parts[1]), dong: parts[2] ? dec(parts[2]) : undefined }
  if (parts[0] === 'school' && parts[1] && parts.length === 2) return { kind: 'school', name: dec(parts[1]) }
  if (parts[0] === 'privacy' && parts.length === 1) return { kind: 'privacy' }
  return { kind: 'home' }
}

export function href(r: Route): string {
  switch (r.kind) {
    case 'home': return '#/'
    case 'privacy': return '#/privacy'
    case 'school': return `#/school/${enc(r.name)}`
    case 'region': return `#/region/${enc(r.gu)}${r.dong ? `/${enc(r.dong)}` : ''}`
    case 'complex': {
      const q = new URLSearchParams()
      if (r.area != null) q.set('area', String(r.area))
      if (r.floor != null) q.set('floor', String(r.floor))
      const s = q.toString()
      return `#/c/${enc(r.id)}${s ? `?${s}` : ''}`
    }
  }
}
