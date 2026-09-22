import { message } from 'antd'

import { client } from '@/client/client.gen'
import { formatApiError } from '@/utils/errors'

// baseUrl 留空：Vite 代理已把 /api 转发到后端，生产环境同源部署也是空的。
client.setConfig({
  baseUrl: '',
  throwOnError: true,
})

// 全局响应拦截：任何非 2xx 都在这里统一提示，调用方不用逐个处理。
client.interceptors.response.use(async (response) => {
  if (!response.ok) {
    message.error(await formatApiError(response))
  }
  return response
})
