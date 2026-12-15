import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

// 로컬: /api는 analysis API(uvicorn :8000)로 넘긴다 — 배포에서는 같은 호스트의 Ingress가 나눈다
// 브이월드 키: 저장소 루트 .env의 VWORLD_API_KEY (파이프라인 경계 수집과 같은 키). 지도 타일 주소에 들어가 브라우저에 보인다 — 브이월드 지도의 정해진 방식 (설계 5-3)
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, '../..', '')
  return {
    plugins: [react()],
    define: { 'import.meta.env.VITE_VWORLD_KEY': JSON.stringify(env.VITE_VWORLD_KEY ?? env.VWORLD_API_KEY ?? '') },
    // 로컬 API 주소를 바꿀 때 JEGAP_API_URL · JEGAP_AI_URL. /api/ai를 /api보다 먼저 (ai-service :8001)
    server: { proxy: { '/api/ai': env.JEGAP_AI_URL ?? 'http://127.0.0.1:8001', '/api': env.JEGAP_API_URL ?? 'http://127.0.0.1:8000' } },
  }
})
