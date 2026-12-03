import type { ReactNode } from 'react'
import { useCallback, useEffect, useRef, useState } from 'react'

import { SendOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Card, Empty, Input, Space, Spin, Tag } from 'antd'
import ReactMarkdown from 'react-markdown'

import { AgentStepsPanel } from '@/components/AgentStepsPanel'
import { CitationList } from '@/components/CitationList'
import { ConversationSidebar } from '@/components/ConversationSidebar'
import { QueryRoutePanel } from '@/components/QueryRoutePanel'
import { TraceIdPanel } from '@/components/TraceIdPanel'
import { createConversation, getConversation, listConversations } from '@/client/sdk.gen'
import type {
  AgentStep,
  CitationRead,
  ConversationDetail,
  ConversationPage,
  ConversationRead,
  MessageRead,
  QueryRouteRead,
  VerifyResultRead,
} from '@/client/types.gen'
import { streamChat } from '@/api/chatStream'
import { conversationsQueryKey } from '@/api/queryKeys'
import { formatApiError } from '@/utils/errors'

type AssistantStatus = 'pending' | 'streaming' | 'done' | 'error'

interface UiMessage {
  id: string
  role: 'user' | 'assistant'
  content: string
  citations: CitationRead[]
  queryRoute?: QueryRouteRead | null
  agentSteps?: AgentStep[] | null
  verifyResult?: VerifyResultRead | null
  traceId?: string | null
  traceUrl?: string | null
  /** 语义缓存：true 表示本条 assistant 消息来自缓存命中 */
  cacheHit?: boolean
  /** 仅用于"流式中"的 UI 状态，不来自后端 */
  refused?: boolean
  status?: AssistantStatus
  error?: string | null
}

function fromServerMessage(m: MessageRead): UiMessage {
  return {
    id: m.id,
    role: m.role === 'assistant' ? 'assistant' : 'user',
    content: m.content,
    citations: m.citations ?? [],
    queryRoute: m.query_route ?? null,
    agentSteps: m.agent_steps ?? null,
    verifyResult: m.verify_result ?? null,
    traceId: m.trace_id ?? null,
    traceUrl: m.trace_url ?? null,
    cacheHit: Boolean(m.cache_hit),
    // 历史消息：直接按「内容是否等于固定拒答文案」判定，与后端 metadata.refused 等价
    refused: m.role === 'assistant' && m.content === REFUSAL_ANSWER,
    status: 'done',
  }
}

/**
 * 从失败结果里取出可读错误文案。
 *
 * hey-api 的结果是判别联合 {data, error}，但 response 字段类型是
 * Response | undefined，所以这里统一兜底，调用方不用每处都判空。
 */
async function toErrorMessage(
  response: Response | undefined,
  fallback: string,
): Promise<string> {
  if (!response) return fallback
  return formatApiError(response)
}

const DEFAULT_TITLE = '新对话'

/** 与后端 REFUSAL_ANSWER 文案一致；用来判定历史消息是否拒答 */
const REFUSAL_ANSWER = '抱歉，知识库中没有找到与该问题相关的可靠依据。'

export function ChatPage() {
  const queryClient = useQueryClient()
  const [pickedId, setPickedId] = useState<string | null>(null)
  const [messages, setMessages] = useState<UiMessage[]>([])
  const [input, setInput] = useState('')
  const [sending, setSending] = useState(false)
  const listRef = useRef<HTMLDivElement>(null)
  const abortRef = useRef<AbortController | null>(null)

  // 会话列表：用于刷新后恢复上次会话，以及切换历史会话
  const conversationsQuery = useQuery<ConversationPage>({
    queryKey: conversationsQueryKey,
    queryFn: async (): Promise<ConversationPage> => {
      const res = await listConversations({ query: { page: 1, page_size: 100 } })
      if (res.error) throw new Error(await toErrorMessage(res.response, '会话列表加载失败'))
      if (!res.data) throw new Error('会话列表为空')
      return res.data
    },
  })

  // 没手工选过就默认选中列表里最新的一条。
  // 这里用渲染期派生而不是 effect+setState，避免多一次渲染与竞态。
  const conversationId = pickedId ?? conversationsQuery.data?.items?.[0]?.id ?? null
  const setConversationId = setPickedId

  // 会话详情：切换会话时拉历史（含引用与 query_route）
  const detailQuery = useQuery<ConversationDetail>({
    queryKey: ['conversation', conversationId],
    enabled: conversationId != null,
    queryFn: async (): Promise<ConversationDetail> => {
      const res = await getConversation({ path: { conversation_id: conversationId! } })
      if (res.error) throw new Error(await toErrorMessage(res.response, '会话加载失败'))
      if (!res.data) throw new Error('会话数据为空')
      return res.data
    },
  })

  // 历史到达后灌进本地消息列表。
  //
  // 只在「切换到另一个会话」或「首次拿到该会话数据」时同步一次：
  // 流式结束后我们会 invalidate 触发 refetch，若每次都整体覆盖，
  // 会把流式过程中累积的本地状态（尤其是 queryRoute）冲掉。
  const syncedConversationRef = useRef<string | null>(null)
  useEffect(() => {
    if (!detailQuery.data || !conversationId) return
    if (syncedConversationRef.current === conversationId) return
    syncedConversationRef.current = conversationId
    setMessages(detailQuery.data.messages.map(fromServerMessage))
  }, [detailQuery.data, conversationId])

  const createMutation = useMutation({
    mutationFn: async (): Promise<ConversationRead> => {
      const res = await createConversation({ body: { title: DEFAULT_TITLE } })
      if (res.error) throw new Error(await toErrorMessage(res.response, '创建会话失败'))
      if (!res.data) throw new Error('创建会话失败')
      return res.data
    },
    onSuccess: (conv) => {
      setConversationId(conv.id)
      // 新会话当前没有历史：标记为已同步，避免紧随其后的 refetch 在流式
      // 过程中把本地乐观消息覆盖掉。此后这个 ref 不再等于 conversationId，
      // 所以第一轮问答结束后会正常从服务端同步一次完整历史。
      syncedConversationRef.current = conv.id
      setMessages([])
      queryClient.invalidateQueries({ queryKey: ['conversation', conv.id] })
      queryClient.invalidateQueries({ queryKey: conversationsQueryKey })
    },
  })

  // 新消息到达时滚到底部
  useEffect(() => {
    const el = listRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [messages])

  /** 更新最后一条 assistant 消息（流式过程中反复调用）。 */
  const updateAssistant = useCallback(
    (updater: (prev: UiMessage) => UiMessage) => {
      setMessages((prev) => {
        const next = [...prev]
        for (let i = next.length - 1; i >= 0; i -= 1) {
          if (next[i].role === 'assistant') {
            next[i] = updater(next[i])
            break
          }
        }
        return next
      })
    },
    [],
  )

  const handleSend = useCallback(async () => {
    const question = input.trim()
    if (!question || sending) return

    let cid = conversationId
    if (!cid) {
      const conv = await createMutation.mutateAsync()
      cid = conv.id
    }

    setInput('')
    setSending(true)
    setMessages((prev) => [
      ...prev,
      {
        id: `local-user-${Date.now()}`,
        role: 'user',
        content: question,
        citations: [],
        status: 'done',
      },
      {
        id: `local-assistant-${Date.now()}`,
        role: 'assistant',
        content: '',
        citations: [],
        queryRoute: null,
        status: 'pending',
      },
    ])

    const controller = new AbortController()
    abortRef.current = controller

    try {
      await streamChat({
        conversationId: cid,
        question,
        signal: controller.signal,
        onEvent(event) {
          switch (event.type) {
            case 'start':
              updateAssistant((prev) => ({
                ...prev,
                status: 'streaming',
                traceId: event.traceId,
                traceUrl: event.traceUrl,
                cacheHit: event.cacheHit,
              }))
              break
            case 'query_route':
              updateAssistant((prev) => ({ ...prev, queryRoute: event.queryRoute }))
              break
            case 'agent_steps':
              updateAssistant((prev) => ({ ...prev, agentSteps: event.steps }))
              break
            case 'citations':
              updateAssistant((prev) => ({ ...prev, citations: event.citations }))
              break
            case 'token':
              updateAssistant((prev) => ({ ...prev, content: prev.content + event.delta }))
              break
            case 'verify_result':
              updateAssistant((prev) => {
                const verifyResult: VerifyResultRead = {
                  verified: event.verified,
                  reason: event.reason,
                }
                if (!event.verified && event.replacementAnswer) {
                  // 严格按 PRD: verify 失败时整段替换 + 清空引用 + 标 refused
                  return {
                    ...prev,
                    content: event.replacementAnswer,
                    citations: [],
                    refused: true,
                    verifyResult,
                  }
                }
                return { ...prev, verifyResult }
              })
              break
            case 'end':
              updateAssistant((prev) => ({
                ...prev,
                id: event.messageId || prev.id,
                status: 'done',
                refused: prev.refused || event.refused,
              }))
              break
            case 'error':
              updateAssistant((prev) => ({
                ...prev,
                status: 'error',
                error: event.message,
              }))
              break
          }
        },
      })
    } catch (err) {
      updateAssistant((prev) => ({
        ...prev,
        status: 'error',
        error: err instanceof Error ? err.message : '问答处理失败',
      }))
    } finally {
      setSending(false)
      abortRef.current = null
      // 拉一次服务端历史，让本地临时 id 换成真实 id；同时刷新侧栏
      // （首问会自动改标题、消息数也会变，不刷新侧栏就还是旧数据）
      if (cid) {
        await Promise.all([
          queryClient.invalidateQueries({ queryKey: ['conversation', cid] }),
          queryClient.invalidateQueries({ queryKey: conversationsQueryKey }),
        ])
      }
    }
  }, [conversationId, createMutation, input, queryClient, sending, updateAssistant])

  return (
    <div style={{ display: 'flex', gap: 16, height: 'calc(100vh - 160px)' }}>
      {/* 左：会话侧栏（列表 / 新建 / 删除） */}
      <Card
        size="small"
        style={{ width: 260, flexShrink: 0 }}
        styles={{ body: { padding: 0, height: '100%', overflow: 'hidden' } }}
      >
        <ConversationSidebar
          currentId={conversationId}
          onSelect={setConversationId}
          onDeleted={() => {
            // 当前会话被删：清空本地消息并重置已同步标记，
            // 让 conversationId 自动回落到列表里最新的一条
            setConversationId(null)
            syncedConversationRef.current = null
            setMessages([])
          }}
          onCreateNew={() => createMutation.mutate()}
          isCreating={createMutation.isPending}
        />
      </Card>

      {/* 右：对话区 */}
      <Card
        size="small"
        style={{ flex: 1, display: 'flex', flexDirection: 'column' }}
        styles={{
          body: {
            flex: 1,
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden',
            padding: 12,
          },
        }}
      >
        <div
          ref={listRef}
          style={{ flex: 1, overflowY: 'auto', paddingInlineEnd: 8 }}
        >
          {detailQuery.isFetching && messages.length === 0 ? (
            <div style={{ textAlign: 'center', padding: 40 }}>
              <Spin />
            </div>
          ) : messages.length === 0 ? (
            <Empty
              style={{ marginTop: 60 }}
              description="提问试试，例如「一类城市的住宿费上限是多少？」"
            />
          ) : (
            messages.map((m) => <MessageBubble key={m.id} message={m} />)
          )}
        </div>

        <Space.Compact style={{ marginTop: 12, width: '100%' }}>
          <Input.TextArea
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="输入问题，Enter 发送 / Shift+Enter 换行"
            autoSize={{ minRows: 1, maxRows: 4 }}
            disabled={sending}
            onPressEnter={(e) => {
              if (!e.shiftKey) {
                e.preventDefault()
                void handleSend()
              }
            }}
          />
          <Button
            type="primary"
            icon={<SendOutlined />}
            loading={sending}
            onClick={() => void handleSend()}
            disabled={!input.trim()}
          >
            发送
          </Button>
        </Space.Compact>
      </Card>
    </div>
  )
}

/** assistant 气泡顶部状态条：拒答提示 + 校验结果 Tag/Alert。
 *
 * 优先级: 拒答提示在最上（用户最关心「答案是否可信」），校验结果其次。
 * 拒答场景下不再单独展示 verify Alert，避免重复告警。
 */
function AssistantHeader({ message }: { message: UiMessage }) {
  if (message.refused) {
    return (
      <Alert
        type="warning"
        showIcon
        title="未在知识库中找到可靠依据"
        description={
          message.verifyResult && message.verifyResult.verified === false
            ? `答案校验未通过: ${message.verifyResult.reason ?? '缺乏引用支撑'}，已替换为拒答`
            : undefined
        }
        style={{ marginBottom: 8 }}
      />
    )
  }
  // 缓存命中与已校验是并列的状态指示，不互斥
  // （命中场景下没有 verify，但允许同时展示）
  const tags: ReactNode[] = []
  if (message.cacheHit) {
    tags.push(
      <Tag key="cache" color="cyan">
        缓存命中
      </Tag>,
    )
  }
  if (message.verifyResult?.verified === true) {
    tags.push(
      <Tag key="verified" color="green">
        已校验
      </Tag>,
    )
  }
  if (tags.length === 0) return null
  return <div style={{ marginBottom: 8 }}>{tags}</div>
}


function MessageBubble({ message }: { message: UiMessage }) {
  const isUser = message.role === 'user'

  return (
    <div
      style={{
        display: 'flex',
        justifyContent: isUser ? 'flex-end' : 'flex-start',
        marginBottom: 16,
      }}
    >
      <div
        style={{
          maxWidth: '86%',
          background: isUser ? '#1677ff' : '#fff',
          color: isUser ? '#fff' : 'inherit',
          border: isUser ? 'none' : '1px solid #f0f0f0',
          borderRadius: 8,
          padding: '10px 14px',
        }}
      >
        {!isUser && message.error ? (
          <Alert type="error" showIcon title={message.error} style={{ marginBottom: 8 }} />
        ) : null}

        {!isUser ? <AssistantHeader message={message} /> : null}

        {/* 渲染顺序对应 SSE 事件到达先后: 先看到 trace 入口，再看到 query 怎么改的 */}
        {!isUser && message.traceId ? (
          <TraceIdPanel traceId={message.traceId} traceUrl={message.traceUrl} />
        ) : null}

        {isUser ? (
          <div style={{ whiteSpace: 'pre-wrap' }}>{message.content}</div>
        ) : message.content ? (
          <div className="markdown-body" style={{ fontSize: 14 }}>
            <ReactMarkdown>{message.content}</ReactMarkdown>
          </div>
        ) : message.status === 'error' ? null : (
          <Spin size="small" />
        )}

        {!isUser && message.queryRoute ? (
          <QueryRoutePanel queryRoute={message.queryRoute} />
        ) : null}

        {!isUser && message.agentSteps && message.agentSteps.length > 0 ? (
          <AgentStepsPanel steps={message.agentSteps} />
        ) : null}

        {!isUser && message.citations.length > 0 ? (
          <CitationList citations={message.citations} messageId={message.id} />
        ) : null}

        {!isUser && message.status === 'streaming' ? (
          <Tag color="processing" style={{ marginTop: 8 }}>
            生成中…
          </Tag>
        ) : null}
      </div>
    </div>
  )
}
