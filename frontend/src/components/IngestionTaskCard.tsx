import { Alert, Progress, Space, Tag, Typography } from 'antd'

import type { IngestionTaskRead } from '@/client/types.gen'

const { Text } = Typography

const TASK_TYPE_LABEL: Record<IngestionTaskRead['task_type'], string> = {
  ingest: '首次入库',
  reindex: '增量重建',
}

const TASK_STATUS_COLOR: Record<IngestionTaskRead['status'], string> = {
  pending: 'default',
  running: 'processing',
  success: 'success',
  failed: 'error',
}

const TASK_STATUS_LABEL: Record<IngestionTaskRead['status'], string> = {
  pending: '排队中',
  running: '执行中',
  success: '已完成',
  failed: '失败',
}

/** 单条入库任务的进度卡片。详情页「最近一次入库任务」用。 */
export function IngestionTaskCard({ task }: { task: IngestionTaskRead }) {
  // pending 阶段还没确定 progress_total，按 0% 展示
  const percent =
    (task.progress_total ?? 0) > 0
      ? Math.min(
          100,
          Math.round(((task.progress_done ?? 0) / (task.progress_total ?? 1)) * 100),
        )
      : 0

  // antd 6 把 Space 的 direction 换成了 orientation
  return (
    <Space orientation="vertical" size="middle" style={{ width: '100%' }}>
      <Space wrap>
        <Tag>{TASK_TYPE_LABEL[task.task_type]}</Tag>
        <Tag color={TASK_STATUS_COLOR[task.status]}>
          {TASK_STATUS_LABEL[task.status]}
        </Tag>
        <Text type="secondary">
          创建于 {new Date(task.created_at).toLocaleString('zh-CN')}
        </Text>
        {task.started_at ? (
          <Text type="secondary">
            开始于 {new Date(task.started_at).toLocaleString('zh-CN')}
          </Text>
        ) : null}
        {task.finished_at ? (
          <Text type="secondary">
            结束于 {new Date(task.finished_at).toLocaleString('zh-CN')}
          </Text>
        ) : null}
      </Space>
      <Progress
        percent={percent}
        status={
          task.status === 'failed'
            ? 'exception'
            : task.status === 'success'
              ? 'success'
              : 'active'
        }
        // 把进度条上的文字从默认百分比换成「已完成 / 总数」，更直观
        format={() =>
          (task.progress_total ?? 0) > 0
            ? `${task.progress_done} / ${task.progress_total}`
            : task.status === 'success'
              ? '完成'
              : '等待中'
        }
      />
      {task.error_message ? (
        <Alert type="error" showIcon title="任务失败" description={task.error_message} />
      ) : null}
    </Space>
  )
}
