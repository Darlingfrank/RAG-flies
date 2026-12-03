import { fetchEventSource } from '@microsoft/fetch-event-source'

import type { AgentStep, CitationRead, QueryRouteRead } from '@/client/types.gen'
import { getAuthToken, useAuthStore } from '@/stores/authStore'

export interface ChatStartEvent {
  type: 'start'
  userMessageId: string
  /** LangSmith trace_id；未启用观测时为 null */
  traceId: string | null
  /** LangSmith UI 跳转 URL；后端按 LANGSMITH_RUN_URL_PREFIX 拼好下发，未配置为 null */
  traceUrl: string | null
  /** 语义缓存：true 表示本次回答来自缓存命中，跳过了图与 LLM */
  cacheHit: boolean
}

export interface ChatQueryRouteEvent {
  type: 'query_route'
  queryRoute: QueryRouteRead
}

export interface ChatAgentStepsEvent {
  type: 'agent_steps'
  steps: AgentStep[]
}

export interface ChatCitationsEvent {
  type: 'citations'
  citations: CitationRead[]
}

export interface ChatTokenEvent {
  type: 'token'
  delta: string
}

export interface ChatVerifyResultEvent {
  type: 'verify_result'
  verified: boolean
  reason: string | null
  /**
   * verified=false 时后端给出的替换文本（统一拒答文案）。
   * 前端按它整段覆盖流式出来的 answer，与 PRD「校验失败 → 拒答替换」对齐。
   */
  replacementAnswer: string | null
}

export interface ChatEndEvent {
  type: 'end'
  messageId: string
  refused: boolean
}

export interface ChatErrorEvent {
  type: 'error'
  message: string
}

export type ChatStreamEvent =
  | ChatStartEvent
  | ChatQueryRouteEvent
  | ChatAgentStepsEvent
  | ChatCitationsEvent
  | ChatTokenEvent
  | ChatVerifyResultEvent
  | ChatEndEvent
  | ChatErrorEvent

export interface StreamChatOptions {
  conversationId: string
  question: string
  signal?: AbortSignal
  /** 每个 SSE 事件到达时回调；调用方按 type 做判别联合分支。 */
  onEvent: (event: ChatStreamEvent) => void
}

/**
 * 不可恢复的 SSE 错误（如 401）。
 *
 * fetch-event-source 默认会把失败当"网络抖动"不断重连；鉴权失败重连多少次
 * 都不会成功，必须用一个专属异常让它立刻停止。
 */
export class FatalSseError extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'FatalSseError'
  }
}

/** 后端错误事件里 {code, message} 的形状。 */
interface ErrorPayload {
  code?: string
  message?: string
}

/** 后端 message_end 事件里 {message_id, refused} 的形状。 */
interface EndPayload {
  message_id?: string
  refused?: boolean
}

/** 后端 verify_result 事件里 {verified, reason, replacement_answer} 的形状。 */
interface VerifyResultPayload {
  verified?: boolean
  reason?: string | null
  replacement_answer?: string | null
}

/**
 * 调用 POST /api/conversations/{id}/chat 并以 SSE 逐事件回调。
 *
 * 事件协议（与后端 ChatService.stream_answer 约定一致）：
 *   message_start → query_route → agent_steps → citations → token...
 *     → [verify_result] → message_end
 * message_start 携带 user_message_id / trace_id / trace_url
 * 拒答路径不发 verify_result（拒答本身已经是终态）。
 * 任何阶段出错后端会发 error 事件并提前结束。
 *
 * 注意用 POST，所以不能用浏览器原生 EventSource —— 它只支持 GET。
 */
export async function streamChat({
  conversationId,
  question,
  signal,
  onEvent,
}: StreamChatOptions): Promise<void> {
  // SSE 基于 @microsoft/fetch-event-source，不会自动经过 client 拦截器，
  // 这里需要手动填 token
  const token = getAuthToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    Accept: 'text/event-stream',
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  await fetchEventSource(`/api/conversations/${conversationId}/chat`, {
    method: 'POST',
    headers,
    body: JSON.stringify({ question }),
    signal,
    // 默认的 fetch-event-source 会在连接断开后自动重连，
    // 问答场景重连会重复提问，所以这里直接失败让调用方处理。
    openWhenHidden: true,
    async onopen(response) {
      // 401 时与全局 HTTP 拦截器对齐：清登录态 + 跳登录页
      if (response.status === 401) {
        useAuthStore.getState().logout()
        if (window.location.pathname !== '/login') {
          const back = window.location.pathname + window.location.search
          window.location.replace(`/login?back=${encodeURIComponent(back)}`)
        }
        throw new FatalSseError('请先登录')
      }
      if (!response.ok) {
        throw new FatalSseError(`连接失败（${response.status}）`)
      }
    },
    onmessage(msg) {
      // msg.event 是 SSE 的 event: 字段，msg.data 是 data: 字段的原始文本
      const data: unknown = msg.data ? JSON.parse(msg.data) : {}
      switch (msg.event) {
        case 'message_start':
          onEvent({
            type: 'start',
            userMessageId:
              (data as { user_message_id?: string }).user_message_id ?? '',
            traceId: (data as { trace_id?: string | null }).trace_id ?? null,
            traceUrl: (data as { trace_url?: string | null }).trace_url ?? null,
            cacheHit: Boolean((data as { cache_hit?: boolean }).cache_hit),
          })
          break
        case 'query_route':
          onEvent({ type: 'query_route', queryRoute: data as QueryRouteRead })
          break
        case 'agent_steps':
          onEvent({
            type: 'agent_steps',
            steps: (data as { steps?: AgentStep[] }).steps ?? [],
          })
          break
        case 'citations':
          onEvent({
            type: 'citations',
            citations: (data as { citations?: CitationRead[] }).citations ?? [],
          })
          break
        case 'token':
          onEvent({ type: 'token', delta: (data as { delta?: string }).delta ?? '' })
          break
        case 'verify_result': {
          const verify = data as VerifyResultPayload
          onEvent({
            type: 'verify_result',
            verified: Boolean(verify.verified),
            reason: verify.reason ?? null,
            replacementAnswer: verify.replacement_answer ?? null,
          })
          break
        }
        case 'message_end': {
          const end = data as EndPayload
          onEvent({
            type: 'end',
            messageId: end.message_id ?? '',
            refused: Boolean(end.refused),
          })
          break
        }
        case 'error': {
          const err = data as ErrorPayload
          onEvent({ type: 'error', message: err.message || '问答处理失败' })
          break
        }
        default:
          // 未知事件类型直接忽略，保证后端加新事件时前端不会崩
          break
      }
    },
    onerror(err) {
      // 抛出即终止重连；调用方会收到 error 事件（若尚未结束）
      throw err
    },
  })
}
