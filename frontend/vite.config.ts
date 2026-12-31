import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev proxy target; override when 8000 is taken: VITE_API_TARGET=http://127.0.0.1:8100
const apiTarget = process.env.VITE_API_TARGET ?? 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': {
        target: apiTarget,
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: 'dist',
    sourcemap: true,
  },
})