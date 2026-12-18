// 금액 표시 · 호가 입력 해석 (단위: 만원)

export function won(man: number): string {
  const v = Math.round(man)
  const eok = Math.floor(v / 10000)
  const rest = v % 10000
  if (eok === 0) return `${rest.toLocaleString('ko-KR')}만`
  return rest === 0 ? `${eok}억` : `${eok}억 ${rest.toLocaleString('ko-KR')}만`
}

// "12억 3천" · "12억 3,500" · "12.3억" · "123000"(만원) → 만원. 못 읽으면 null (6-2: 자릿수 실수를 막으려고 미리 보기를 함께 보여 준다)
export function parseAsking(text: string): number | null {
  const s = text.replace(/[,\s원]/g, '')
  if (!s) return null
  if (/^\d+$/.test(s)) return Number(s)
  const m = s.match(/^(\d+(?:\.\d+)?)억(?:(\d+(?:\.\d+)?)(천만|천|만)?)?$/)
  if (!m) return null
  const eok = Number(m[1]) * 10000
  if (!m[2]) return Math.round(eok)
  const n = Number(m[2])
  const unit = m[3] === '천' || m[3] === '천만' ? 1000 : m[3] === '만' ? 1 : n < 10 ? 1000 : 1   // "12억3" = 3천, "12억3500" = 3,500만
  return Math.round(eok + n * unit)
}

// 지도 말풍선용 짧은 금액: 1억 이상은 소수 한 자리 억 (28.5억), 그 아래는 만 단위
export function wonShort(man: number): string {
  return man >= 10000 ? `${(man / 10000).toFixed(1)}억` : `${Math.round(man).toLocaleString('ko-KR')}만`
}

// 5단계 색 번호 (0 ~ 4). breaks = API 분위수 경계 4개, 경계값은 위 단계
export function step(value: number, breaks: number[]): 0 | 1 | 2 | 3 | 4 {
  return breaks.filter((b) => value >= b).length as 0 | 1 | 2 | 3 | 4
}

// 면적: ㎡ 먼저, 괄호에 평 (사용자 2026-12-06). 평은 ㎡와 함께만 — 계량법 제6조 ③ · 시행규칙 제2조.
// 공급면적을 아는 평형은 흔히 부르는 평형도 앞에 (사용자 2026-12-07). 모르면 전용 평만
export function area(m2: number, supply?: number): string {
  return `${m2}㎡(${supply ? `${Math.round(supply / 3.3058)}평형 · ` : ''}실 ${Math.round(m2 / 3.3058)}평)`   // '실' = 실평수: 사람들이 아는 공급 평형('34평')과 헷갈리지 않게 (사용자 2026-12-07)
}
