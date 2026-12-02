import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// 로컬: /api는 analysis API(uvicorn :8000)로 넘긴다 — 배포에서는 같은 호스트의 Ingress가 나눈다
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } },
})
