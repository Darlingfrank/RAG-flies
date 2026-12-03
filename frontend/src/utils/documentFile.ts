import { getAuthToken } from '@/stores/authStore'

const MARKDOWN_MIMES = new Set([
  'text/markdown',
  'text/x-markdown',
  'text/plain',
])

const PREVIEWABLE_MIMES = new Set([
  'application/pdf',
  'text/html',
  'application/xhtml+xml',
  ...MARKDOWN_MIMES,
])

/**
 * 构造文档下载 / 预览地址。
 *
 * 走相对路径 /api/...，由 vite 代理或生产环境 nginx 转发；
 * 优点是不依赖前端部署在哪个域名 / 端口，避免写死后端绝对地址。
 */
export function buildDocumentFileUrl(
  documentId: string,
  options: { download?: boolean } = {},
): string {
  const param = options.download ? '1' : '0'
  const token = getAuthToken()
  const base = `/api/documents/${documentId}/file?download=${param}`
  // iframe 预览 / <a> 下载都无法自定义请求头，只能把 token 放 query。
  // 后端 download 接口支持 ?token= 作为 Authorization header 的替代。
  return token ? `${base}&token=${encodeURIComponent(token)}` : base
}

/** 浏览器能直接内联预览的 MIME 类型。DOCX 不行 */
export function canPreviewInline(mimeType: string): boolean {
  return PREVIEWABLE_MIMES.has(mimeType)
}

export function isMarkdownMime(mimeType: string): boolean {
  return MARKDOWN_MIMES.has(mimeType)
}

export function isPdfMime(mimeType: string): boolean {
  return mimeType === 'application/pdf'
}

export function isHtmlMime(mimeType: string): boolean {
  return mimeType === 'text/html' || mimeType === 'application/xhtml+xml'
}

/** 人类可读的文件大小。列表页与详情页共用。 */
export function formatSize(size: number): string {
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(2)} MB`
}
