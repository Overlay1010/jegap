// 첫 화면 (설계 4-2): 가운데 질문 카드 + 예시 칩 + 최근 4주 많이 오른 구. 지도를 움직이면 카드를 위로 접는다
import { useState } from 'react'
import type { MapData } from '../api.ts'
import { T } from '../copy.ts'
import { go } from '../load.tsx'
import { href, placed, type Area } from '../route.ts'
import SearchBox from '../SearchBox.tsx'
import { Footer } from '../Footer.tsx'

export default function Home({ data, area, collapsed }: { data?: MapData; area: Area; collapsed: boolean }) {
  const type = data?.kind === 'officetel' ? ('officetel' as const) : undefined
  const [example, setExample] = useState({ area, text: '' })   // 지역을 바꾸면 앞 지역의 예시 말은 지운다
  const hot = data && !type ? [...data.gu].filter((g) => g.sale_4w_pct != null).sort((a, b) => b.sale_4w_pct! - a.sale_4w_pct!).slice(0, 3) : []
  return (
    <section className={collapsed ? 'home collapsed' : 'home'} aria-labelledby="home-title">
      <h1 id="home-title">{T.homeTitle}</h1>
      <SearchBox autoFocus={!collapsed} initial={example.area === area ? example.text : ''} type={type} />
      {!collapsed && (
        <>
          <p className="chips">
            <span className="muted">{T.homeExamples}</span>
            {/* 예시를 누르면 그 말로 검색한다 (자동완성에서 고름) */}
            {T.examples[area].map((e) => <button key={e} className="chip" onClick={() => setExample({ area, text: e })}>{e}</button>)}
          </p>
          {hot.length > 0 && (
            <p className="chips">
              <span className="muted">{T.hotGu(area)}</span>
              {hot.map((g) => <button key={g.gu} className="chip warm" onClick={() => go(href({ kind: 'region', gu: g.gu, dong: undefined, ...placed(area) }))}>{g.gu} {g.sale_4w_pct! >= 0 ? '+' : ''}{g.sale_4w_pct!.toFixed(2)}%</button>)}
            </p>
          )}
          <Footer />
        </>
      )}
    </section>
  )
}
