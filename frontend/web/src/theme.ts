// 테마: 저장한 값(localStorage, 쿠키 아님) → 없으면 기기 설정 (설계 4-1). DOM을 쓰지 않는다 (node --test)
export type Theme = 'light' | 'dark'
export const THEME_KEY = 'jegap_theme'

export function initialTheme(saved: string | null, prefersDark: boolean): Theme {
  return saved === 'light' || saved === 'dark' ? saved : prefersDark ? 'dark' : 'light'
}
