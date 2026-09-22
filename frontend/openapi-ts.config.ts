import { defineConfig } from '@hey-api/openapi-ts'

export default defineConfig({
  // 用本地静态描述文件，后端未启动时也能重新生成
  input: './openapi.json',
  output: {
    path: './src/client',
    // 注意: 0.99.0 起 output.format 已弃用，改用 postProcess
    postProcess: ['prettier'],
  },
  plugins: [
    '@hey-api/typescript',
    '@hey-api/sdk',
  ],
})
