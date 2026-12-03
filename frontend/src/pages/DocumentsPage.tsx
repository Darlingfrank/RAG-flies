import { useState } from 'react'

import { Link } from 'react-router-dom'

import {
  App as AntdApp,
  Button,
  Form,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Tooltip,
  Typography,
  Upload,
  message,
} from 'antd'
import type { TableProps, UploadProps } from 'antd'
import {
  DeleteOutlined,
  InboxOutlined,
  RedoOutlined,
  ReloadOutlined,
} from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
  deleteDocument,
  listDocuments,
  retryDocument,
  uploadDocument,
} from '@/client/sdk.gen'
import type { DocumentRead } from '@/client/types.gen'
import {
  getStatusColor,
  getStatusLabel,
  isTerminalStatus,
} from '@/utils/documentStatus'
import { useAuthStore } from '@/stores/authStore'
import { formatSize } from '@/utils/documentFile'
import { PermissionTagsField } from '@/components/PermissionTagsField'

const { Title, Paragraph } = Typography

const ACCEPTED = '.pdf,.docx,.md,.markdown,.html,.htm'

type StatusFilter = DocumentRead['status'] | 'all'

const STATUS_OPTIONS: { label: string; value: StatusFilter }[] = [
  { label: '全部状态', value: 'all' },
  { label: '上传中', value: 'uploading' },
  { label: '解析中', value: 'parsing' },
  { label: '索引中', value: 'indexing' },
  { label: '已就绪', value: 'ready' },
  { label: '失败', value: 'failed' },
]

// 与后端 DocumentService._DELETABLE_STATUSES 同步。前端这一层做交互校验，
// 避免用户点了删除才收到 400。
const DELETABLE_STATUSES: ReadonlySet<DocumentRead['status']> = new Set([
  'ready',
  'failed',
  'uploading',
])

export function DocumentsPage() {
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all')
  const queryClient = useQueryClient()

  const listQuery = useQuery({
    queryKey: ['documents', page, pageSize, statusFilter],
    queryFn: async () => {
      const res = await listDocuments({
        query: {
          page,
          page_size: pageSize,
          status: statusFilter === 'all' ? undefined : statusFilter,
        },
      })
      return res.data
    },
    // 列表里若存在非终态条目，每 3 秒轮询一次状态
    refetchInterval: (query) => {
      const data = query.state.data
      if (!data) return false
      const hasInflight = data.items.some((d) => !isTerminalStatus(d.status))
      return hasInflight ? 3000 : false
    },
  })

  const invalidateList = () =>
    queryClient.invalidateQueries({ queryKey: ['documents'] })

  const uploadMutation = useMutation({
    // 显式声明返回 DocumentRead：hey-api 的返回是
    // { data, error: undefined } | { data: undefined, error } 判别联合，
    // 不判空的话 res.data 是 DocumentRead | undefined，onSuccess 里访问
    // doc.name 会在 strict 下报 TS18048。
    mutationFn: async ({
      file,
      tags,
    }: {
      file: File
      tags: string[]
    }): Promise<DocumentRead> => {
      const res = await uploadDocument({
        body: {
          file,
          // 后端是 Form 字段，用 JSON 数组字符串传；空数组传 null 表示公开
          permission_tags: tags.length > 0 ? JSON.stringify(tags) : null,
        },
      })
      if (!res.data) {
        throw new Error('上传失败：服务端未返回文档信息')
      }
      return res.data
    },
    onSuccess: (doc) => {
      message.success(`${doc.name} 已提交，后台处理中`)
      invalidateList()
    },
  })

  const retryMutation = useMutation({
    mutationFn: async (id: string): Promise<DocumentRead> => {
      const res = await retryDocument({ path: { document_id: id } })
      if (!res.data) {
        throw new Error('重试失败：服务端未返回文档信息')
      }
      return res.data
    },
    onSuccess: () => {
      message.success('已重新提交解析')
      invalidateList()
    },
  })

  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      await deleteDocument({ path: { document_id: id } })
      return id
    },
    onSuccess: () => {
      message.success('文档已删除')
      invalidateList()
    },
  })

  const [uploadOpen, setUploadOpen] = useState(false)
  const isAdmin = useAuthStore((s) => Boolean(s.user?.isAdmin))

  const columns: TableProps<DocumentRead>['columns'] = [
    {
      title: '文件名',
      dataIndex: 'name',
      // 给一个明确的 width：其余列都是固定宽度，不指定的话
      // 表格布局会把这一列压到几乎为 0（文件名显示成 "Ul..."）
      width: 280,
      ellipsis: true,
      render: (name: string, record) => (
        <Link to={`/documents/${record.id}`}>{name}</Link>
      ),
    },
    {
      title: '类型',
      dataIndex: 'mime_type',
      width: 150,
      ellipsis: true,
    },
    {
      title: '大小',
      dataIndex: 'size',
      width: 95,
      render: formatSize,
    },
    {
      title: '版本',
      dataIndex: 'version',
      width: 80,
      render: (version: number | undefined) => (
        <Tag color="purple">v{version ?? 1}</Tag>
      ),
    },
    {
      title: '状态',
      dataIndex: 'status',
      width: 100,
      render: (status: DocumentRead['status']) => (
        <Tag color={getStatusColor(status)}>{getStatusLabel(status)}</Tag>
      ),
    },
    {
      title: '上传时间',
      dataIndex: 'created_at',
      width: 130,
      render: (value: string) => new Date(value).toLocaleString('zh-CN'),
    },
    {
    title: '权限标签',
    dataIndex: 'permission_tags',
    width: 200,
    render: (tags: string[] | undefined) =>
      (tags ?? []).length === 0 ? (
        <Tag>公开</Tag>
      ) : (
        <Space size={4} wrap>
          {(tags ?? []).map((tag) => (
            <Tag color={tag === '*' ? 'gold' : 'blue'} key={tag}>
              {tag}
            </Tag>
          ))}
        </Space>
      ),
  },
]

// 删除 / 重试是管理员专属操作，普通用户不展示这一列
if (isAdmin) {
  columns.push({
    title: '操作',
    key: 'actions',
    width: 150,
      render: (_, record) => {
        const canDelete = DELETABLE_STATUSES.has(record.status)
        const canRetry = record.status === 'failed'
        return (
          <Space>
            {canRetry ? (
              <Button
                type="link"
                size="small"
                icon={<RedoOutlined />}
                loading={
                  retryMutation.isPending &&
                  retryMutation.variables === record.id
                }
                onClick={() => retryMutation.mutate(record.id)}
              >
                重试
              </Button>
            ) : null}
            <Tooltip title={canDelete ? '' : '文档处理中，无法删除'}>
              <Popconfirm
                title="确认删除该文档？"
                description="将同时删除文档内容、所有切片以及云端源文件，无法恢复。"
                okText="删除"
                okButtonProps={{ danger: true }}
                cancelText="取消"
                disabled={!canDelete}
                onConfirm={() => deleteMutation.mutate(record.id)}
              >
                <Button
                  type="link"
                  size="small"
                  danger
                  icon={<DeleteOutlined />}
                  disabled={!canDelete}
                  loading={
                    deleteMutation.isPending &&
                    deleteMutation.variables === record.id
                  }
                >
                  删除
                </Button>
              </Popconfirm>
            </Tooltip>
        </Space>
      )
    },
  })
}

  return (
    <div>
      <Title level={3}>文档管理</Title>
      <Paragraph type="secondary">
        支持 PDF、DOCX、Markdown、HTML。上传后后台异步完成解析、切分、向量化与入库，
        状态会自动刷新。
      </Paragraph>
      <Space style={{ marginBottom: 16 }} wrap>
        {isAdmin ? (
          <Button
            type="primary"
            icon={<InboxOutlined />}
            onClick={() => setUploadOpen(true)}
          >
            上传文档
          </Button>
        ) : null}
        <Button
          icon={<ReloadOutlined />}
          onClick={() => listQuery.refetch()}
          loading={listQuery.isFetching}
        >
          刷新
        </Button>
        <Select
          value={statusFilter}
          onChange={(v: StatusFilter) => {
            setStatusFilter(v)
            setPage(1)
          }}
          options={STATUS_OPTIONS}
          style={{ width: 140 }}
        />
      </Space>
      <Table<DocumentRead>
        rowKey="id"
        loading={listQuery.isLoading}
        columns={columns}
        dataSource={listQuery.data?.items ?? []}
        scroll={{ x: 900 }}
        pagination={{
          current: page,
          pageSize,
          total: listQuery.data?.total ?? 0,
          showSizeChanger: true,
          onChange: (nextPage, nextSize) => {
            setPage(nextPage)
            setPageSize(nextSize)
          },
        }}
      />

      {isAdmin ? (
        <UploadModal
          open={uploadOpen}
          onClose={() => setUploadOpen(false)}
          onUpload={(file, tags) => uploadMutation.mutate({ file, tags })}
        />
      ) : null}
    </div>
  )
}

interface UploadFormValues {
  files?: { originFileObj?: File }[]
  permission_tags?: string[]
}

function UploadModal({
  open,
  onClose,
  onUpload,
}: {
  open: boolean
  onClose: () => void
  onUpload: (file: File, tags: string[]) => void
}) {
  const { message } = AntdApp.useApp()
  const [form] = Form.useForm<UploadFormValues>()

  const uploadProps: UploadProps = {
    multiple: false,
    accept: ACCEPTED,
    maxCount: 1,
    // 用 form 控制提交，选完文件不立刻上传
    beforeUpload: () => false,
  }

  const handleOk = async () => {
    try {
      const values = await form.validateFields()
      const file = values.files?.[0]?.originFileObj as File | undefined
      if (!file) {
        message.error('请先选择文件')
        return
      }
      onUpload(file, values.permission_tags ?? [])
      form.resetFields()
      onClose()
    } catch {
      // validateFields 失败时 antd 已在表单上标红
    }
  }

  return (
    <Modal
      title="上传文档"
      open={open}
      onCancel={() => {
        form.resetFields()
        onClose()
      }}
      onOk={handleOk}
      destroyOnHidden
    >
      <Form<UploadFormValues> form={form} layout="vertical">
        <Form.Item
          name="files"
          label="选择文件"
          valuePropName="fileList"
          getValueFromEvent={(e) => (Array.isArray(e) ? e : e?.fileList)}
          rules={[{ required: true, message: '请选择文件' }]}
        >
          <Upload {...uploadProps}>
            <Button icon={<InboxOutlined />}>点击选择文件</Button>
          </Upload>
        </Form.Item>
        <Form.Item
          name="permission_tags"
          label="权限标签"
          extra="留空视为公开（所有登录用户可见）；填入后仅拥有匹配标签的角色可见"
        >
          <PermissionTagsField placeholder='例如: hr、sales、"public"' />
        </Form.Item>
      </Form>
    </Modal>
  )
}
