/** 引用来源 Tag 的元信息。 */
export interface SourceTagMeta {
  color: string
  label: string
}

/**
 * 把 CitationRead.retrieval_meta.sources 映射成来源 Tag。
 *
 * 语义：
 * - 两路都命中 -> 混合（紫）：向量语义 + 关键词精确匹配互相印证
 * - 仅向量      -> 向量（蓝）
 * - 仅关键词    -> 关键词（橙）
 *
 * 历史消息（第 6 章之前写入的）没有 retrieval_meta，返回 null 表示不渲染 Tag。
 */
export function formatSourceTag(sources?: string[]): SourceTagMeta | null {
  if (!sources || sources.length === 0) return null
  const hasVector = sources.includes('vector')
  const hasKeyword = sources.includes('keyword')
  if (hasVector && hasKeyword) return { color: 'purple', label: '混合' }
  if (hasVector) return { color: 'blue', label: '向量' }
  if (hasKeyword) return { color: 'orange', label: '关键词' }
  return null
}

/**
 * 引用卡片的 DOM 锚点 id。
 *
 * 放在这里而不是 CitationList.tsx：组件文件只应导出组件，
 * 混出普通函数会让 react-refresh 无法局部热更新。
 */
export function anchorId(messageId: string, ordinal: number): string {
  return `citation-${messageId}-${ordinal}`
}

/**
 * 折叠面板的 key。
 *
 * 用 ordinal 而不是 citation.id：SSE 流式阶段引用还没落库，
 * citation.id 是 undefined，5 条引用会撞成同一个 key `panel-undefined`，
 * 触发 React 的重复 key 警告并导致面板复用错乱。
 * ordinal 是 prompt 里的「片段 N」编号，一条消息内必然唯一。
 */
export function panelKey(c: { ordinal: number }): string {
  return `panel-${c.ordinal}`
}
