import { Collapse, Tag, Typography } from 'antd'
import { Link } from 'react-router-dom'

import type { CitationRead } from '@/client/types.gen'
import { anchorId, formatSourceTag, panelKey } from '@/utils/citationSource'

const { Paragraph } = Typography

interface CitationListProps {
  citations: CitationRead[]
  messageId: string
}

/**
 * assistant 消息下方的参考资料列表。
 *
 * ordinal 是 prompt 里给 LLM 看到的「片段 N」编号，与回答正文中的 [N]
 * 角标一一对应，所以这里直接用 ordinal 渲染而不是数组下标 ——
 * 下标会随排序变化而串号。
 *
 * 来源 Tag 来自 retrieval_meta.sources，用于区分这条引用是向量路、
 * 关键词路还是两路共同召回；历史消息没有 retrieval_meta 时不渲染 Tag。
 */
export function CitationList({ citations, messageId }: CitationListProps) {
  if (citations.length === 0) return null

  const items = citations.map((c) => {
    const sourceTag = formatSourceTag(c.retrieval_meta?.sources)
    const rerankScore = c.retrieval_meta?.rerank_score
    return {
      key: panelKey(c),
      label: (
        <span id={anchorId(messageId, c.ordinal)}>
          <Tag color="blue" style={{ marginInlineEnd: 8 }}>
            [{c.ordinal}]
          </Tag>
          {sourceTag ? (
            <Tag color={sourceTag.color} style={{ marginInlineEnd: 8 }}>
              {sourceTag.label}
            </Tag>
          ) : null}
          {rerankScore != null ? (
            <Tag color="gold" style={{ marginInlineEnd: 8 }}>
              rerank {rerankScore.toFixed(2)}
            </Tag>
          ) : null}
          {c.document_id ? (
            <Link to={`/documents/${c.document_id}`}>{c.document_name}</Link>
          ) : (
            <span>{c.document_name}</span>
          )}
          {c.page_no !== null && c.page_no !== undefined ? (
            <span style={{ marginInlineStart: 8, color: '#999' }}>
              第 {c.page_no} 页
            </span>
          ) : null}
        </span>
      ),
      children: (
        <Paragraph
          style={{ whiteSpace: 'pre-wrap', marginBottom: 0, color: '#555' }}
          ellipsis={{ rows: 6, expandable: true, symbol: '展开' }}
        >
          {c.quote}
        </Paragraph>
      ),
    }
  })

  return (
    <div style={{ marginTop: 12 }}>
      <div
        style={{ fontSize: 12, color: '#888', fontWeight: 600, marginBottom: 4 }}
      >
        参考资料（{citations.length}）
      </div>
      <Collapse size="small" ghost items={items} />
    </div>
  )
}
