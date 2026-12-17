import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const target = process.env.LEILI_API_TARGET || 'http://127.0.0.1:8077'
const server = {
  host: '127.0.0.1',
  port: 5178,
  strictPort: true,
  proxy: { '/api/media/v1': { target } },
}

export default defineConfig({
  plugins: [vue()],
  base: process.env.LEILI_WEB_BASE || '/',
  server,
  preview: server,
})
