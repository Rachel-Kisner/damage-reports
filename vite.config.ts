import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/auth': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/notifications': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/reports': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/buildings': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/return-home-package-jobs': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/settlement-processes': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/system-health': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
