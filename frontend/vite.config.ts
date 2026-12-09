import path from 'node:path'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const rootDir = path.resolve(__dirname, '..')
  const env = loadEnv(mode, rootDir, '')

  const authUrl = process.env.VITE_NEON_AUTH_URL || env.VITE_NEON_AUTH_URL || env.NEON_AUTH_BASE_URL || ''
  const realtimeUrl = process.env.VITE_NEON_REALTIME_URL || env.VITE_NEON_REALTIME_URL || env.NEON_REALTIME_URL || ''
  const apiBaseUrl =
    process.env.VITE_API_BASE_URL ||
    env.VITE_API_BASE_URL ||
    (mode === 'production' ? 'https://geoai-7x9g.onrender.com' : '')

  return {
    plugins: [react()],
    define: {
      'import.meta.env.VITE_NEON_AUTH_URL': JSON.stringify(authUrl),
      'import.meta.env.VITE_NEON_REALTIME_URL': JSON.stringify(realtimeUrl),
      'import.meta.env.VITE_API_BASE_URL': JSON.stringify(apiBaseUrl),
    },
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
  }
})
