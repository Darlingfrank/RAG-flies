import type { AgentStep } from '@/client/types.gen'

/** Agent 每种动作的色卡与中文标签。 */
export const ACTION_META: Record<
  AgentStep['action'],
  { color: string; label: string }
> = {
  initial: { color: 'default', label: '初始检索' },
  proceed: { color: 'green', label: '继续生成' },
  rewrite_query: { color: 'blue', label: '改写 Query' },
  switch_route: { color: 'purple', label: '切换策略' },
  refuse: { color: 'red', label: '提前拒答' },
}
