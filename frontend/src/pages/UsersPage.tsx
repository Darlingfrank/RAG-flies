import { DeleteOutlined, PlusOutlined } from '@ant-design/icons'
import {
  App as AntdApp,
  Button,
  Checkbox,
  Form,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Table,
  Tag,
  Typography,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useState } from 'react'

import {
  useAssignUserRolesMutation,
  useCreateUserMutation,
  useDeleteUserMutation,
  useUpdateUserMutation,
  useUsers,
} from '@/api/users'
import { useRoles } from '@/api/roles'
import type { UserRead } from '@/client/types.gen'
import { useAuthStore } from '@/stores/authStore'

const { Title, Text } = Typography

interface UserFormValues {
  username: string
  display_name: string
  password?: string
  status: 'active' | 'disabled'
  role_ids: string[]
}

export function UsersPage() {
  const { message } = AntdApp.useApp()
  const currentUser = useAuthStore((s) => s.user)

  const [page, setPage] = useState(1)
  const pageSize = 20
  const { data, isLoading } = useUsers(page, pageSize)
  const { data: roles } = useRoles()

  const createMutation = useCreateUserMutation()
  const updateMutation = useUpdateUserMutation()
  const assignMutation = useAssignUserRolesMutation()
  const deleteMutation = useDeleteUserMutation()

  const [open, setOpen] = useState(false)
  const [target, setTarget] = useState<UserRead | null>(null)
  const [form] = Form.useForm<UserFormValues>()

  const openCreate = () => {
    setTarget(null)
    form.resetFields()
    form.setFieldsValue({ status: 'active', role_ids: [] })
    setOpen(true)
  }

  const openEdit = (record: UserRead) => {
    setTarget(record)
    form.setFieldsValue({
      username: record.username,
      display_name: record.display_name,
      password: '',
      status: record.status,
      role_ids: (record.roles ?? []).map((r) => r.id),
    })
    setOpen(true)
  }

  async function onFinish(values: UserFormValues) {
    // 编辑态密码留空 = 不修改，所以这里不能用 required 规则
    if (!target && !values.password) {
      message.error('请设置初始密码')
      return
    }
    try {
      if (!target) {
        await createMutation.mutateAsync({
          username: values.username.trim(),
          display_name: values.display_name.trim(),
          password: values.password ?? '',
          role_ids: values.role_ids,
        })
        message.success('已创建')
      } else {
        // 1) 基础字段；password 留空时不更新
        await updateMutation.mutateAsync({
          userId: target.id,
          body: {
            display_name: values.display_name,
            status: values.status,
            password: values.password ? values.password : null,
          },
        })
        // 2) 角色单独 PUT，避免和 password 校验干扰
        await assignMutation.mutateAsync({
          userId: target.id,
          body: { role_ids: values.role_ids },
        })
        message.success('已保存')
      }
      form.resetFields()
      setOpen(false)
    } catch {
      // 拦截器已经弹过 message.error
    }
  }

  const roleOptions = (roles ?? []).map((r) => ({
    label: r.name === 'admin' ? `${r.name}（管理员）` : r.name,
    value: r.id,
  }))

  const columns: ColumnsType<UserRead> = [
    { title: '用户名', dataIndex: 'username', width: 160 },
    { title: '昵称', dataIndex: 'display_name', width: 160 },
    {
      title: '状态',
      dataIndex: 'status',
      width: 90,
      render: (v: string) =>
        v === 'active' ? <Tag color="success">启用</Tag> : <Tag color="error">禁用</Tag>,
    },
    {
      title: '角色',
      width: 220,
      render: (_, record) =>
        (record.roles ?? []).length === 0 ? (
          <Text type="secondary">-</Text>
        ) : (
          <Space wrap>
            {(record.roles ?? []).map((role) => (
              <Tag key={role.id} color={role.name === 'admin' ? 'gold' : undefined}>
                {role.name}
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
            title="删除该用户？"
            okType="danger"
            disabled={record.id === currentUser?.id}
            onConfirm={async () => {
              try {
                await deleteMutation.mutateAsync(record.id)
                message.success('已删除')
              } catch {
                // 拦截器已提示
              }
            }}
          >
            <Button
              size="small"
              danger
              icon={<DeleteOutlined />}
              disabled={record.id === currentUser?.id}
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
          用户管理
        </Title>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>
          新建用户
        </Button>
      </Space>

      <Table
        rowKey="id"
        loading={isLoading}
        columns={columns}
        dataSource={data?.items ?? []}
        pagination={{
          current: page,
          pageSize,
          total: data?.total ?? 0,
          onChange: (p) => setPage(p),
          showSizeChanger: false,
        }}
        scroll={{ x: 800 }}
      />

      <Modal
        open={open}
        title={target ? `编辑用户 ${target.username}` : '新建用户'}
        onCancel={() => setOpen(false)}
        onOk={() => form.submit()}
        confirmLoading={
          createMutation.isPending || updateMutation.isPending || assignMutation.isPending
        }
        // 刻意不加 destroyOnHidden：Form 只挂载一次就常驻，form 实例始终 formHooked=true。
        // 否则首次打开 Modal 前调用 form.setFieldsValue/resetFields 会触发
        // antd 的 "Instance created by `useForm` is not connected to any Form element" 延迟警告。
        width={520}
      >
        <Form<UserFormValues>
          form={form}
          layout="vertical"
          onFinish={onFinish}
          autoComplete="off"
        >
          <Form.Item
            name="username"
            label="用户名"
            rules={[{ required: true, message: '请输入用户名' }]}
          >
            <Input disabled={Boolean(target)} placeholder="登录名，创建后不可改" />
          </Form.Item>

          <Form.Item
            name="display_name"
            label="昵称"
            rules={[{ required: true, message: '请输入昵称' }]}
          >
            <Input placeholder="展示用名称" />
          </Form.Item>

          <Form.Item
            name="password"
            label={target ? '重置密码（留空不修改）' : '初始密码'}
            rules={
              target
                ? [{ min: 4, message: '密码长度至少 4 位' }]
                : [
                    { required: true, message: '请输入初始密码' },
                    { min: 4, message: '密码长度至少 4 位' },
                  ]
            }
          >
            <Input.Password placeholder={target ? '留空表示不修改' : '至少 4 位'} />
          </Form.Item>

          <Form.Item name="status" label="状态" rules={[{ required: true }]}>
            <Select
              options={[
                { label: '启用', value: 'active' },
                { label: '禁用', value: 'disabled' },
              ]}
            />
          </Form.Item>

          <Form.Item name="role_ids" label="角色">
            <Checkbox.Group options={roleOptions} />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
