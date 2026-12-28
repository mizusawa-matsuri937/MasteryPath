import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'

const proxy = {
  '/api': {
    target: process.env.MP_API_TARGET || 'http://127.0.0.1:8000',
    changeOrigin: false,
  },
}

export default defineConfig({
  plugins: [react()],
  server: { proxy },
  preview: { proxy },
  build: {
    target: ['chrome110', 'edge110', 'safari16'],
    rollupOptions: { output: { manualChunks: { math: ['katex'] } } },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./tests/setup.ts'],
    include: ['{tests,reports,mistakes}/**/*.test.{ts,tsx}'],
    restoreMocks: true,
    unstubGlobals: true,
  },
})
