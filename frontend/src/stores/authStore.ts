import { create } from 'zustand'

interface AuthState {
  user: { id: string; name: string } | null
  token: string | null
  setAuth: (user: AuthState['user'], token: string | null) => void
  logout: () => void
}

/**
 * 只保存登录态与用户信息，不存服务端数据。
 * 目前仅占位，后续接入 JWT 认证时再扩展。
 */
export const useAuthStore = create<AuthState>((set) => ({
  user: null,
  token: null,
  setAuth: (user, token) => set({ user, token }),
  logout: () => set({ user: null, token: null }),
}))
