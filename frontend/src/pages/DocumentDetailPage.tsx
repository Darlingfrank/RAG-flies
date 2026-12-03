import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import { Link, useNavigate, useParams } from 'react-router-dom'

import {
  Alert,
  Button,
  Card,
  Descriptions,
  Empty,
  Listy,
  Modal,
  Pagination,
  Popconfirm,
  Result,
  Skeleton,
  Space,
  Statistic,
  Tag,
  Typography,
  message,
} from 'antd'
import {
  ArrowLeftOutlined,
  CloudUploadOutlined,
  DeleteOutlined,
  DownloadOutlined,
  EyeOutlined,
  RedoOutlined,
} from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import ReactMarkdown from 'react-markdown'

import {
  deleteDocument,
  getDocument,
  getDocumentChunk,
  listDocumentChunks,
  reindexDocument,
  retryDocument,
  updateDocumentPermissionTags,
} from '@/client/sdk.gen'
import type {
  DocumentChunkDetail,
  DocumentChunkRead,
  DocumentRead,
} from '@/client/types.gen'
import {
  getStatusColor,
  getStatusLabel,
  isTerminalStatus,
} from '@/utils/documentStatus'
import {
  buildDocumentFileUrl,
  canPreviewInline,
  formatSize,
  isHtmlMime,
  isMarkdownMime,
  isPdfMime,
} from '@/utils/documentFile'
import { IngestionTaskCard } from '@/components/IngestionTaskCard'
import { PermissionTagsField } from '@/components/PermissionTagsField'
import { useAuthStore } from '@/stores/authStore'

const { Title, Text, Paragraph } = Typography

const CHUNK_PAGE_SIZE = 20

const DELETABLE_STATUSES: ReadonlySet<DocumentRead['status']> = new Set([
  'ready',
  'failed',
  'uploading',
])

/* ------------------------------- 预览区 ------------------------------- */

function MarkdownPreview({ url }: { url: string }) {
  const [content, setContent] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  // 不记录当前数据属于哪个 url：如果两者不一致，说明 url 变了、数据还没回来。
  // 这样可以在「渲染期」直接判定为加载中，避免在 effect 里同步 setState
  // （那会触发一次多余的级联渲染，react-hooks 的 set-state-in-effect 会告警）。
  const [loadedUrl, setLoadedUrl] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    fetch(url)
      .then(async (r) => {
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
        return r.text()
      })
      .then((text) => {
        // cancelled 标记防止卸载后才 setState，避免竞态
        if (cancelled) return
        setContent(text)
        setLoadedUrl(url)
      })
      .catch((e: Error) => {
        if (cancelled) return
        setError(e.message)
        setLoadedUrl(url)
      })
    return () => {
      cancelled = true
    }
  }, [url])

  // 数据与当前 url 不匹配 => 视为加载中（渲染期派生，无需 effect）
  if (loadedUrl !== url) return <Skeleton active />
  if (error) {
    return <Alert type="error" title="加载 Markdown 失败" description={error} />
  }
  if (content === null) return <Skeleton active />
  return (
    <div style={{ padding: 16, maxHeight: 600, overflow: 'auto' }}>
      <ReactMarkdown>{content}</ReactMarkdown>
    </div>
  )
}

function PreviewArea({
  mimeType,
  previewUrl,
}: {
  mimeType: string
  previewUrl: string
}) {
  if (isPdfMime(mimeType) || isHtmlMime(mimeType)) {
    return (
      <iframe
        title="document-preview"
        src={previewUrl}
        style={{ width: '100%', height: 600, border: '1px solid #f0f0f0' }}
      />
    )
  }
  if (isMarkdownMime(mimeType)) {
    // key 让 url 变化时组件整体重置，语义比手动清空 state 更明确
    return <MarkdownPreview key={previewUrl} url={previewUrl} />
  }
  return (
    <Alert
      type="info"
      showIcon
      title="该格式不支持内联预览"
      description="DOCX 等富文本格式请下载后用本地编辑器查看。"
    />
  )
}

/* ------------------------------ 切分结果 ------------------------------ */

interface ChunksQueryResult {
  isLoading: boolean
  data:
    | {
        items: DocumentChunkRead[]
        total: number
        stats?: {
          total: number
          avg_length: number
          min_length: number
          max_length: number
        } | null
      }
    | undefined
}

function ChunksSection({
  docStatus,
  chunksQuery,
  page,
  onPageChange,
  onPickChunk,
}: {
  docStatus: DocumentRead['status']
  chunksQuery: ChunksQueryResult
  page: number
  onPageChange: (p: number) => void
  onPickChunk: (id: string) => void
}) {
  if (docStatus !== 'ready') {
    return <Empty description="等待入库完成后显示切分结果" />
  }
  if (chunksQuery.isLoading || !chunksQuery.data) {
    return <Skeleton active />
  }
  const { items, total, stats } = chunksQuery.data
  if (total === 0) return <Empty description="没有 chunk" />
  return (
    <>
      {stats ? (
        <Space size="large" style={{ marginBottom: 16 }} wrap>
          <Statistic title="切片总数" value={stats.total} />
          <Statistic title="平均字符数" value={stats.avg_length} />
          <Statistic title="最短" value={stats.min_length} />
          <Statistic title="最长" value={stats.max_length} />
        </Space>
      ) : null}
      {/* antd 6 把 List 换成了 Listy（items + itemRender），旧 List 已 deprecated */}
      <Listy<DocumentChunkRead>
        items={items}
        rowKey={(chunk) => chunk.id}
        itemRender={(chunk) => (
          <div
            style={{
              cursor: 'pointer',
              padding: '10px 12px',
              // Listy 没有 bordered prop，用分隔线保留旧 List 的边框观感
              borderBottom: '1px solid #f0f0f0',
            }}
            onClick={() => onPickChunk(chunk.id)}
          >
            <Space wrap style={{ marginBottom: 4 }}>
              <Text strong>#{chunk.chunk_index}</Text>
              {chunk.page_no != null ? (
                <Tag color="blue">第 {chunk.page_no} 页</Tag>
              ) : null}
              {chunk.section_path ? (
                <Text type="secondary" ellipsis style={{ maxWidth: 320 }}>
                  {chunk.section_path}
                </Text>
              ) : null}
              {chunk.label ? <Tag color="purple">{chunk.label}</Tag> : null}
              <Tag>字数 {chunk.char_count}</Tag>
              <Text type="secondary" code>
                {chunk.chunk_hash.slice(0, 8)}
              </Text>
            </Space>
            <Paragraph
              type="secondary"
              style={{ marginBottom: 0, whiteSpace: 'pre-wrap' }}
            >
              {chunk.content_excerpt}
            </Paragraph>
          </div>
        )}
      />
      <Pagination
        style={{ marginTop: 16, textAlign: 'right' }}
        align="end"
        current={page}
        pageSize={CHUNK_PAGE_SIZE}
        total={total}
        showSizeChanger={false}
        onChange={onPageChange}
      />
    </>
  )
}

/* ------------------------------ chunk 详情 ---------------------------- */

function ChunkDetailBody({ chunk }: { chunk: DocumentChunkDetail }) {
  return (
    <>
      <Space wrap style={{ marginBottom: 12 }}>
        <Text strong>#{chunk.chunk_index}</Text>
        {chunk.page_no != null ? (
          <Tag color="blue">第 {chunk.page_no} 页</Tag>
        ) : null}
        {chunk.label ? <Tag color="purple">{chunk.label}</Tag> : null}
        <Tag>字数 {chunk.char_count}</Tag>
        <Text type="secondary" code>
          {chunk.chunk_hash}
        </Text>
      </Space>
      {chunk.section_path ? (
        <Paragraph type="secondary">{chunk.section_path}</Paragraph>
      ) : null}
      <pre
        style={{
          background: '#fafafa',
          border: '1px solid #f0f0f0',
          padding: 12,
          maxHeight: 480,
          overflow: 'auto',
          whiteSpace: 'pre-wrap',
          wordBreak: 'break-word',
          margin: 0,
        }}
      >
        {chunk.content}
      </pre>
    </>
  )
}

/* -------------------------------- 主组件 ------------------------------- */

export function DocumentDetailPage() {
  const { id = '' } = useParams<{ id: string }>()
  const isAdmin = useAuthStore((s) => Boolean(s.user?.isAdmin))
  const [tagsOpen, setTagsOpen] = useState(false)
  const navigate = useNavigate()
  const queryClient = useQueryClient()

  const [chunkPage, setChunkPage] = useState(1)
  const [activeChunkId, setActiveChunkId] = useState<string | null>(null)

  const docQuery = useQuery({
    queryKey: ['documents', 'detail', id],
    queryFn: async () => {
      const res = await getDocument({ path: { document_id: id } })
      return res.data
    },
    enabled: !!id,
    refetchInterval: (q) => {
      const data = q.state.data
      if (!data) return false
      return isTerminalStatus(data.status) ? false : 3000
    },
  })

  const doc = docQuery.data

  // admin 上传新版本文件 -> 触发增量重建
  const reindexMutation = useMutation({
    mutationFn: async (file: File) => {
      const res = await reindexDocument({
        path: { document_id: id },
        body: { file },
      })
      return res.data!
    },
    onSuccess: () => {
      message.success('已提交换新索引，正在解析与增量更新')
      void queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })

  const reindexInputRef = useRef<HTMLInputElement>(null)
  const onPickReindexFile: React.ChangeEventHandler<HTMLInputElement> = (e) => {
    const file = e.target.files?.[0]
    if (file) {
      reindexMutation.mutate(file)
    }
    // 清空 input，让相同文件名也能再次触发 onChange
    e.target.value = ''
  }

  // admin 改文档可见性标签。成功后失效详情缓存，页面标签立刻更新。
  const tagsMutation = useMutation({
    mutationFn: async (tags: string[]) =>
      await updateDocumentPermissionTags({
        path: { document_id: id },
        body: { permission_tags: tags },
      }),
    onSuccess: () => {
      message.success('权限标签已更新')
      void queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })

  const chunksQuery = useQuery({
    queryKey: ['documents', 'detail', id, 'chunks', chunkPage],
    queryFn: async () => {
      const res = await listDocumentChunks({
        path: { document_id: id },
        query: { page: chunkPage, page_size: CHUNK_PAGE_SIZE },
      })
      return res.data
    },
    // 仅 ready 时拉取；非 ready 状态下也没有完整 chunks
    enabled: !!id && doc?.status === 'ready',
  })

  const chunkDetailQuery = useQuery({
    queryKey: ['documents', 'detail', id, 'chunk', activeChunkId],
    queryFn: async () => {
      const res = await getDocumentChunk({
        path: { document_id: id, chunk_id: activeChunkId as string },
      })
      return res.data
    },
    enabled: !!activeChunkId,
  })

  const retryMutation = useMutation({
    mutationFn: async (): Promise<DocumentRead> => {
      const res = await retryDocument({ path: { document_id: id } })
      if (!res.data) throw new Error('重试失败：服务端未返回文档信息')
      return res.data
    },
    onSuccess: () => {
      message.success('已重新提交解析')
      queryClient.invalidateQueries({ queryKey: ['documents'] })
    },
  })

  const deleteMutation = useMutation({
    mutationFn: async () => {
      await deleteDocument({ path: { document_id: id } })
    },
    onSuccess: () => {
      message.success('文档已删除')
      queryClient.invalidateQueries({ queryKey: ['documents'] })
      navigate('/documents')
    },
  })

  const previewUrl = useMemo(
    () => buildDocumentFileUrl(id, { download: false }),
    [id],
  )
  const downloadUrl = useMemo(
    () => buildDocumentFileUrl(id, { download: true }),
    [id],
  )

  const closeChunkModal = useCallback(() => setActiveChunkId(null), [])

  if (docQuery.isLoading) return <Skeleton active />

  // 文档不存在 / 无权限时后端返回 404（不泄漏存在性），
  // 以前这里直接 return null 会渲染出一片空白，看不出发生了什么。
  if (docQuery.isError || !doc) {
    return (
      <Result
        status="404"
        title="文档不存在或无权访问"
        subTitle="该文档可能已被删除，或者你的账号没有查看它的权限。"
        extra={
          <Link to="/documents">
            <Button type="primary">返回文档列表</Button>
          </Link>
        }
      />
    )
  }

  const canDelete = DELETABLE_STATUSES.has(doc.status)
  const canRetry = doc.status === 'failed'
  const supportsInlinePreview = canPreviewInline(doc.mime_type)

  return (
    <div>
      <Space style={{ marginBottom: 16 }} wrap>
        <Link to="/documents">
          <Button icon={<ArrowLeftOutlined />}>返回文档列表</Button>
        </Link>
        <Button icon={<DownloadOutlined />} href={downloadUrl} target="_blank" rel="noreferrer">
          下载
        </Button>
        {supportsInlinePreview ? (
          <Button icon={<EyeOutlined />} href={previewUrl} target="_blank" rel="noreferrer">
            新窗口打开
          </Button>
        ) : null}
        {canRetry ? (
          <Button
            icon={<RedoOutlined />}
            loading={retryMutation.isPending}
            onClick={() => retryMutation.mutate()}
          >
            重试解析
          </Button>
        ) : null}
        {/* 原生的 <input type="file"> 长得很丑且样式不可控，所以隐藏起来用 useRef
            拿到 DOM 引用，点击自定义按钮时调 ref.current?.click() 间接触发文件选择弹窗 */}
        {isAdmin ? (
          <>
            <input
              ref={reindexInputRef}
              type="file"
              accept=".pdf,.docx,.md,.markdown,.html,.htm"
              style={{ display: 'none' }}
              onChange={onPickReindexFile}
            />
            <Button
              icon={<CloudUploadOutlined />}
              disabled={!isTerminalStatus(doc.status)}
              loading={reindexMutation.isPending}
              onClick={() => reindexInputRef.current?.click()}
            >
              上传新版本
            </Button>
          </>
        ) : null}
        <Popconfirm
          title="确认删除该文档？"
          description="将同时删除文档内容、所有切片以及云端源文件，无法恢复。"
          okText="删除"
          okButtonProps={{ danger: true }}
          cancelText="取消"
          disabled={!canDelete}
          onConfirm={() => deleteMutation.mutate()}
        >
          <Button
            danger
            icon={<DeleteOutlined />}
            disabled={!canDelete}
            loading={deleteMutation.isPending}
          >
            删除
          </Button>
        </Popconfirm>
      </Space>

      <Title level={3} style={{ marginBottom: 16 }}>
        {doc.name}
      </Title>

      {doc.status === 'failed' && doc.error_message ? (
        <Alert
          type="error"
          title="入库失败"
          description={doc.error_message}
          showIcon
          style={{ marginBottom: 16 }}
        />
      ) : null}

      <Descriptions bordered column={1} size="middle" style={{ marginBottom: 24 }}>
        <Descriptions.Item label="状态">
          <Tag color={getStatusColor(doc.status)}>{getStatusLabel(doc.status)}</Tag>
        </Descriptions.Item>
        <Descriptions.Item label="ID">{doc.id}</Descriptions.Item>
        <Descriptions.Item label="文件 hash">{doc.file_hash}</Descriptions.Item>
        <Descriptions.Item label="MIME 类型">{doc.mime_type}</Descriptions.Item>
        <Descriptions.Item label="大小">{formatSize(doc.size)}</Descriptions.Item>
        <Descriptions.Item label="版本">
          <Tag color="purple">v{doc.version ?? 1}</Tag>
        </Descriptions.Item>
        <Descriptions.Item label="上传时间">
          {new Date(doc.created_at).toLocaleString('zh-CN')}
        </Descriptions.Item>
        <Descriptions.Item label="更新时间">
          {new Date(doc.updated_at).toLocaleString('zh-CN')}
        </Descriptions.Item>
        <Descriptions.Item label="权限标签">
          <Space wrap>
            {(doc.permission_tags ?? []).length === 0 ? (
              <Tag>公开</Tag>
            ) : (
              (doc.permission_tags ?? []).map((tag) => (
                <Tag color={tag === '*' ? 'gold' : 'blue'} key={tag}>
                  {tag}
                </Tag>
              ))
            )}
            {isAdmin ? (
              <Button size="small" type="link" onClick={() => setTagsOpen(true)}>
                编辑
              </Button>
            ) : null}
          </Space>
        </Descriptions.Item>
      </Descriptions>

      {doc.latest_task ? (
        <Card title="最近一次入库任务" style={{ marginBottom: 24 }}>
          <IngestionTaskCard task={doc.latest_task} />
        </Card>
      ) : null}

      <Card title="原文预览" style={{ marginBottom: 24 }}>
        <PreviewArea mimeType={doc.mime_type} previewUrl={previewUrl} />
      </Card>

      <Card title="切分结果">
        <ChunksSection
          docStatus={doc.status}
          chunksQuery={chunksQuery}
          page={chunkPage}
          onPageChange={setChunkPage}
          onPickChunk={setActiveChunkId}
        />
      </Card>

      <Modal
        title="Chunk 完整内容"
        open={!!activeChunkId}
        onCancel={closeChunkModal}
        footer={null}
        width={720}
      >
        {chunkDetailQuery.isLoading ? (
          <Skeleton active />
        ) : chunkDetailQuery.data ? (
          <ChunkDetailBody chunk={chunkDetailQuery.data} />
        ) : null}
      </Modal>

      {isAdmin && doc ? (
        <PermissionTagsModal
          open={tagsOpen}
          initialTags={doc.permission_tags ?? []}
          loading={tagsMutation.isPending}
          onCancel={() => setTagsOpen(false)}
          onSubmit={(tags) => {
            tagsMutation.mutate(tags, {
              onSuccess: () => setTagsOpen(false),
            })
          }}
        />
      ) : null}
    </div>
  )
}

function PermissionTagsModal({
  open,
  initialTags,
  loading,
  onCancel,
  onSubmit,
}: {
  open: boolean
  initialTags: string[]
  loading: boolean
  onCancel: () => void
  onSubmit: (tags: string[]) => void
}) {
  const [tags, setTags] = useState<string[]>(initialTags)

  return (
    <Modal
      title="编辑权限标签"
      open={open}
      onCancel={onCancel}
      onOk={() => onSubmit(tags)}
      confirmLoading={loading}
      destroyOnHidden
    >
      <Paragraph type="secondary" style={{ marginBottom: 12 }}>
        留空表示公开（所有登录用户可见）；填入标签后，只有拥有匹配标签的角色才能看到该文档。
      </Paragraph>
      <PermissionTagsField value={tags} onChange={setTags} />
    </Modal>
  )
}
