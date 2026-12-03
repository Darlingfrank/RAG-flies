import { Select } from 'antd'

import type { BadCaseCategory } from '@/api/evaluation'
import { BAD_CASE_CATEGORY_LABELS } from '@/utils/badCaseCategory'

/**
 * value / onChange 声明为可选: 本组件既能独立使用，也能直接放进 antd `Form.Item`
 * —— 后者靠 React.cloneElement 在运行时注入这两个 prop，TS 静态检查看不到。
 */
interface Props {
  value?: BadCaseCategory | null
  onChange?: (value: BadCaseCategory | null) => void
  allowClear?: boolean
  style?: React.CSSProperties
  placeholder?: string
}

export function BadCaseCategorySelect({
  value,
  onChange,
  allowClear = true,
  style,
  placeholder = '选择归因类别',
}: Props) {
  return (
    <Select
      value={value ?? undefined}
      onChange={(v) => onChange?.((v as BadCaseCategory) ?? null)}
      onClear={() => onChange?.(null)}
      allowClear={allowClear}
      placeholder={placeholder}
      style={{ minWidth: 200, ...style }}
      options={(Object.keys(BAD_CASE_CATEGORY_LABELS) as BadCaseCategory[]).map((key) => ({
        value: key,
        label: BAD_CASE_CATEGORY_LABELS[key],
      }))}
    />
  )
}
