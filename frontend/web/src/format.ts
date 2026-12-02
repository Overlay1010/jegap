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
