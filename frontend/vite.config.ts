import { svelte } from '@sveltejs/vite-plugin-svelte'
import { defineConfig } from 'vite'

// 개발 중에는 API 요청을 server(FastAPI)로 넘긴다 (architecture.md 2절).
export default defineConfig({
  plugins: [svelte()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:8000',
    },
  },
})
