// 아래 안내 = 감정평가 아님 한 줄 + 개인정보 안내 링크 (모든 화면, 사용자 2026-12-06). 기준일은 위 막대, 가격대 뜻 · 신고 중 안내는 단지 패널의 그 자리에.
import { T } from './copy.ts'

export function Footer() {
  return (
    <footer className="foot">
      <p>{T.footerNotAppraisal}</p>
      <p><a href="#/privacy">{T.privacyLink}</a></p>
    </footer>
  )
}
