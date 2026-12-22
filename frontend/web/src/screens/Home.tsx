// 첫 화면 (설계 4-2): 가운데 질문 카드 + 예시 칩 + 최근 4주 많이 오른 구. 지도를 움직이면 카드를 위로 접는다
import { useState } from 'react'
import type { MapData } from '../api.ts'
import { T } from '../copy.ts'
import { go } from '../load.tsx'
import { href } from '../route.ts'
import SearchBox from '../SearchBox.tsx'
import { Footer } from '../Footer.tsx'

export default function Home({ data, collapsed }: { data?: MapData; collapsed: boolean }) {
  const type = data?.kind === 'officetel' ? ('officetel' as const) : undefined
  const [q, setQ] = useState('')
  const hot = data && !type ? [...data.gu].filter((g) => g.sale_4w_pct != null).sort((a, b) => b.sale_4w_pct! - a.sale_4w_pct!).slice(0, 3) : []
  return (
    <section className={collapsed ? 'home collapsed' : 'home'} aria-labelledby="home-title">
      <h1 id="home-title">{T.homeTitle}</h1>
      <SearchBox autoFocus={!collapsed} initial={q} type={type} />
      {!collapsed && (
        <>
          <p className="chips">
            <span className="muted">{T.homeExamples}</span>
            {/* 예시를 누르면 그 말로 검색한다 (자동완성에서 고름) */}
            {T.examples.map((e) => <button key={e} className="chip" onClick={() => setQ(e)}>{e}</button>)}
          </p>
          {hot.length > 0 && (
            <p className="chips">
              <span className="muted">{T.hotGu}</span>
              {hot.map((g) => <button key={g.gu} className="chip warm" onClick={() => go(href({ kind: 'region', gu: g.gu, dong: undefined }))}>{g.gu} {g.sale_4w_pct! >= 0 ? '+' : ''}{g.sale_4w_pct!.toFixed(2)}%</button>)}
            </p>
          )}
          <Footer />
        </>
      )}
    </section>
  )
}
