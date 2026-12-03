import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import {
  App as AntdApp,
  Button,
  Form,
  Input,
  Modal,
  Popconfirm,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useState } from 'react'

import {
  useCreateRoleMutation,
  useDeleteRoleMutation,
  useRoles,
  useUpdateRoleMutation,
} from '@/api/roles'
import { PermissionTagsField } from '@/components/PermissionTagsField'
import type { RoleRead } from '@/client/types.gen'

const { Title, Text } = Typography

// 与后端 role_service.PROTECTED_ROLE_NAMES 对齐：内置角色不允许删除
const PROTECTED_ROLE_NAMES = new Set(['admin', 'user'])

interface RoleFormValues {
  name: string
  description: string
  permission_tags: string[]
}

export function RolesPage() {
  const { message } = AntdApp.useApp()
  const { data, isLoading } = useRoles()
  const createMutation = useCreateRoleMutation()
  const updateMutation = useUpdateRoleMutation()
  const deleteMutation = useDeleteRoleMutation()

  const [open, setOpen] = useState(false)
  const [target, setTarget] = useState<RoleRead | null>(null)
  const [form] = Form.useForm<RoleFormValues>()

  const openCreate = () => {
    setTarget(null)
    form.resetFields()
    form.setFieldsValue({ description: '', permission_tags: [] })
    setOpen(true)
  }

  const openEdit = (record: RoleRead) => {
    setTarget(record)
    form.setFieldsValue({
      name: record.name,
      description: record.description,
      permission_tags: record.permission_tags ?? [],
    })
    setOpen(true)
  }

  async function onFinish(values: RoleFormValues) {
    try {
      if (!target) {
        await createMutation.mutateAsync({
          name: values.name.trim(),
          description: values.description ?? '',
          permission_tags: values.permission_tags ?? [],
        })
        message.success('已创建')
      } else {
        // name 不允许改：策略代码以角色名为锚（"admin"），后端也刻意不暴露该字段
        await updateMutation.mutateAsync({
          roleId: target.id,
          body: {
            description: values.description ?? '',
            permission_tags: values.permission_tags ?? [],
          },
        })
        message.success('已保存')
      }
      form.resetFields()
      setOpen(false)
    } catch {
      // 拦截器已提示
    }
  }

  const columns: ColumnsType<RoleRead> = [
    {
      title: '角色名',
      dataIndex: 'name',
      width: 180,
      render: (v: string) =>
        PROTECTED_ROLE_NAMES.has(v) ? <Tag color="gold">{v}（内置）</Tag> : <Tag>{v}</Tag>,
    },
    { title: '描述', dataIndex: 'description', ellipsis: true },
    {
      title: '权限标签',
      width: 320,
      render: (_, record) =>
        (record.permission_tags ?? []).length === 0 ? (
          <Text type="secondary">-</Text>
        ) : (
          <Space wrap>
            {(record.permission_tags ?? []).map((t) => (
              <Tag key={t} color={t === '*' ? 'gold' : 'blue'}>
                {t === '*' ? '* 通配（不过滤）' : t}
              </Tag>
            ))}
          </Space>
        ),
    },
    {
      title: '操作',
      width: 170,
      render: (_, record) => (
        <Space>
          <Button type="link" size="small" onClick={() => openEdit(record)}>
            编辑
          </Button>
          <Popconfirm
            title="删除该角色？"
            okType="danger"
            disabled={PROTECTED_ROLE_NAMES.has(record.name)}
            onConfirm={async () => {
              try {
                await deleteMutation.mutateAsync(record.id)
                message.success('已删除')
              } catch {
                // 后端对内置角色返回 400，拦截器已提示
              }
            }}
          >
            <Button
              size="small"
              danger
              icon={<DeleteOutlined />}
              disabled={PROTECTED_ROLE_NAMES.has(record.name)}
            >
              删除
            </Button>
          </Popconfirm>
        </Space>
      ),
    },
  ]

  return (
    <div>
      <Space style={{ marginBottom: 16, width: '100%', justifyContent: 'space-between' }}>
        <Title level={4} style={{ margin: 0 }}>
          角色管理
        </Title>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
          新建角色
        </Button>
      </Space>

      <Table
        rowKey="id"
        loading={isLoading}
        columns={columns}
        dataSource={data ?? []}
        pagination={false}
        scroll={{ x: 700 }}
      />

      <Modal
        open={open}
        title={target ? `编辑角色 ${target.name}` : '新建角色'}
        onCancel={() => setOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={createMutation.isPending || updateMutation.isPending}
        // 刻意不加 destroyOnHidden：Form 只挂载一次就常驻，form 实例始终 formHooked=true。
        // 否则首次打开 Modal 前调用 form.setFieldsValue/resetFields 会触发
        // antd 的 "Instance created by `useForm` is not connected to any Form element" 延迟警告。
        width={520}
      >
        <Form<RoleFormValues>
          form={form}
          layout="vertical"
          onFinish={onFinish}
          autoComplete="off"
        >
          <Form.Item
            name="name"
            label="角色名"
            rules={[{ required: true, message: '请输入角色名' }]}
            extra={target ? '角色名创建后不可修改（权限策略以角色名为锚）' : undefined}
          >
            <Input disabled={Boolean(target)} placeholder="如 hr / finance" />
          </Form.Item>

          <Form.Item name="description" label="描述">
            <Input placeholder="这个角色是做什么的" />
          </Form.Item>

          <Form.Item
            name="permission_tags"
            label="权限标签"
            extra='持 "*" 表示通配（不过滤文档）；留空该角色看不到任何带标签的文档'
          >
            <PermissionTagsField />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
