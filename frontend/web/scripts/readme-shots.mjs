// README 화면 그림 만들기 — 브라우저 테스트와 같은 녹화 API 응답(e2e/fixtures) + 실제 배경지도(브이월드, .env 키)
// DB · API 서버 없이 다시 만들 수 있다. 실행: (frontend/web에서) npx vite --port 4173 --strictPort  →  다른 창에서 node scripts/readme-shots.mjs
// 결과: docs/images/*.png 와 GIF용 프레임 docs/images/frames/*.png (GIF는 scripts/make_demo_gif.py로 합친다)
import { chromium } from '@playwright/test'
import { mkdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

const ROOT = join(import.meta.dirname, '..', '..', '..')
const OUT = join(ROOT, 'docs', 'images')
const FR = join(OUT, 'frames')
mkdirSync(FR, { recursive: true })
const F = (n) => JSON.parse(readFileSync(join(import.meta.dirname, '..', 'e2e', 'fixtures', `${n}.json`), 'utf-8'))
const ids = F('ids')
const BASE = 'http://localhost:4173'

async function fake(page) {
  await page.route('**/api/**', (r) => {
    const u = new URL(r.request().url())
    const p = decodeURIComponent(u.pathname)
    const json = (b) => r.fulfill({ json: b })
    if (p === '/api/meta') return json(F('meta'))
    if (p === '/api/map') return json(F('map'))
    if (p === '/api/complexes') { try { return json(F(`search-${u.searchParams.get('q')}`)) } catch { return json({ items: [], regions: [], schools: [] }) } }
    if (p === `/api/complexes/${ids.helio}`) return json(F('profile'))
    if (p === `/api/complexes/${ids.helio}/fair-price`) return json(F('fair'))
    if (p === `/api/complexes/${ids.helio}/trades`) return json(F('trades'))
    if (p.startsWith('/api/regions/')) return json(F('flow'))
    if (p === '/api/judgments') return json(F('judge'))
    if (p.startsWith('/api/schools/')) return json(F('school'))
    return r.fulfill({ status: 404, json: { detail: 'not recorded' } })
  })
}

const b = await chromium.launch()
let n = 0
const blur = (page) => page.evaluate(() => document.activeElement?.blur())   // 패널을 열면 제목에 초점(키보드용)이 가는데 그림에선 노란 테두리만 남는다
const frame = async (page) => page.screenshot({ path: join(FR, `${String(++n).padStart(2, '0')}.png`) })
const settle = (page, ms = 2500) => page.waitForTimeout(ms)   // 배경지도 타일이 다 오게

// 넓은 화면 · 밝게 — 한 번의 흐름 (GIF 프레임 + 정지 그림)
const page = await b.newPage({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 1 })
await page.addInitScript(() => localStorage.setItem('jegap_theme', 'light'))
await fake(page)
await page.goto(BASE + '/#/'); await page.waitForSelector('.pin'); await settle(page, 6000)
await frame(page); await page.screenshot({ path: join(OUT, 'home.png') })
await page.getByRole('combobox').fill('송파'); await page.waitForSelector('.suggest li'); await settle(page, 800)
await frame(page)
await page.getByRole('option', { name: /^지역\s*송파구/ }).click(); await page.waitForSelector('.cx-list a'); await settle(page, 3500)
await frame(page); await page.screenshot({ path: join(OUT, 'region.png') })
await page.locator('.cx-list a', { hasText: '헬리오시티' }).click(); await page.waitForSelector('.summary .big'); await settle(page, 3000); await blur(page)
await frame(page); await page.screenshot({ path: join(OUT, 'complex.png') })
await page.locator('.drawing').scrollIntoViewIfNeeded(); await settle(page, 600)
await frame(page)
await page.locator('#j-floor').selectOption(String(ids.floor))
await page.locator('#j-ask').fill('28억')
await page.getByRole('button', { name: '비교하기', exact: true }).click(); await page.waitForSelector('.result h3')
await page.locator('.result').scrollIntoViewIfNeeded(); await settle(page, 800)
await frame(page); await page.screenshot({ path: join(OUT, 'judge.png') })
await page.close()

// 어두운 테마 · 휴대폰 (정지 그림만)
const dark = await b.newPage({ viewport: { width: 1280, height: 800 } })
await dark.addInitScript(() => localStorage.setItem('jegap_theme', 'dark'))
await fake(dark)
await dark.goto(`${BASE}/#/region/${encodeURIComponent('송파구')}`); await dark.waitForSelector('.cx-list a'); await settle(dark, 3500)
await dark.screenshot({ path: join(OUT, 'dark.png') }); await dark.close()

const phone = await b.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, hasTouch: true })
await phone.addInitScript(() => localStorage.setItem('jegap_theme', 'light'))
await fake(phone)
await phone.goto(`${BASE}/#/c/${ids.helio}`); await phone.waitForSelector('.summary .big'); await settle(phone, 3000); await blur(phone)
await phone.screenshot({ path: join(OUT, 'phone.png') }); await phone.close()
await b.close()
console.log('frames', n, '→', FR)
