// 브라우저 테스트 (설계 7): 넓은 · 좁은 화면 × 밝게 · 어둡게. API는 녹화한 응답(e2e/fixtures), 배경지도 타일은 가짜 — DB · 키 없이 돈다
import { defineConfig, devices } from '@playwright/test'

const sizes = { wide: { width: 1280, height: 800 }, phone: { width: 390, height: 844 } }
export default defineConfig({
  testDir: 'e2e',
  timeout: 45_000,
  expect: { timeout: 10_000 },   // 지도 화면 4개를 나란히 띄우면 PC가 바쁠 때 첫 패널 로딩이 5초를 넘는다 (2026-12-06, 실패 때 한 테스트 30초+)
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? 'github' : 'list',
  use: { baseURL: 'http://localhost:4173', locale: 'ko-KR', trace: 'retain-on-failure' },
  projects: (['wide', 'phone'] as const).flatMap((s) => (['light', 'dark'] as const).map((c) => ({
    name: `${s}-${c}`,
    use: { ...devices['Desktop Chrome'], viewport: sizes[s], colorScheme: c, hasTouch: s === 'phone', isMobile: false },
  }))),
  webServer: { command: 'node scripts/copy-boundary.mjs && npx vite --port 4173 --strictPort --bypass-lock', url: 'http://localhost:4173', reuseExistingServer: !process.env.CI, timeout: 60_000 },
})
