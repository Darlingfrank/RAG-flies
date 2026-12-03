import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App as AntdApp, ConfigProvider } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { RouterProvider } from 'react-router-dom'

import { router } from '@/routes'
// 副作用导入：初始化 HTTP 客户端并注册全局错误拦截器
import '@/api/client'
import { useAuthStore } from '@/stores/authStore'
import 'antd/dist/reset.css'
import '@/index.css'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      staleTime: 30_000,
      refetchOnWindowFocus: false,
    },
  },
})

// React 初次渲染时 hydrate() 还没执行，token 是 null；
// 如果直接判定「没有 token -> 跳登录页」，刷新页面会先闪一下登录页再跳回原页。
// 所以 RequireAuth 里以 ready 为准先渲染 loading，等 hydrate 执行完再决定。
useAuthStore.getState().hydrate()

const root = document.getElementById('root')
if (!root) throw new Error('root element not found')

createRoot(root).render(
  <StrictMode>
    <ConfigProvider locale={zhCN} theme={{ token: { colorPrimary: '#1677ff' } }}>
      {/* antd App 提供 message / modal / notification 的 context 载体，
          页面里才能用 App.useApp() 拿到与主题一致的实例（静态 message 会丢 context） */}
      <AntdApp>
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </AntdApp>
    </ConfigProvider>
  </StrictMode>,
)
