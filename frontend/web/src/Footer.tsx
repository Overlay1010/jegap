// 아래 안내 3줄 + 개인정보 안내 링크 (설계 4-1, 모든 화면). 기준일은 지도 응답(판)에서
import { createContext, useContext } from 'react'
import type { Meta } from './api.ts'
import { T } from './copy.ts'

export const MetaContext = createContext<Meta | undefined>(undefined)

export function Footer() {
  const meta = useContext(MetaContext)
  return (
    <footer className="foot">
      {meta && <p>{T.footerBase(meta.base_date, meta.confirmed_month)}</p>}
      <p>{T.footerNotAppraisal}</p>
      <p>{T.footerRange}</p>
      <p><a href="#/privacy">{T.privacyLink}</a></p>
    </footer>
  )
}
