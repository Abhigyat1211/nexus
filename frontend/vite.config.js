import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: '127.0.0.1',
    strictPort: true,
    // Preserve the browser's Host header for same-origin CSRF checks.
    proxy: {
      '/ws': { target: 'ws://127.0.0.1:8000', ws: true, changeOrigin: false },
      '/api': { target: 'http://127.0.0.1:8000', changeOrigin: false },
    },
  },
})
