import path from 'node:path'
import { fileURLToPath } from 'node:url'

import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// ESM 下没有 __dirname，用 import.meta.url 推导（等价且类型安全）
const dirname = path.dirname(fileURLToPath(import.meta.url))

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      // '@' 指向 src，避免到处写 ../../..
      '@': path.resolve(dirname, 'src'),
    },
  },
  server: {
    // 端口 3000: Windows 通过 netsh 预留了 5041-5240 等区段，
    // 在 WSL 的 mirrored 网络模式下这些端口无法绑定，故避开 5173。
    // strictPort: 端口被占时直接报错，而不是静默跳到别的端口 ——
    // 避免"服务跑起来了但地址和预期不符"。
    port: 3000,
    strictPort: true,
    // 开发时把 /api 转发到后端，前端代码里直接写 fetch('/api/...') 即可，
    // 无需关心后端地址，也绕开了浏览器跨域限制。
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
