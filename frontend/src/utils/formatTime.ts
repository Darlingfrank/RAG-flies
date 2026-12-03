/** 相对时间格式化：列表 / 卡片上「X 分钟前」这类紧凑展示用。 */

/**
 * 把 ISO 时间格式化成「X 分钟前 / X 小时前 / YYYY-MM-DD」。
 * 侧栏空间紧凑，不展示完整 datetime；超过 7 天降级到日期。
 */
export function formatRelativeTime(iso: string): string {
  const date = new Date(iso)
  const diffMs = Date.now() - date.getTime()
  const minute = 60 * 1000
  const hour = 60 * minute
  const day = 24 * hour
  if (diffMs < minute) return '刚刚'
  if (diffMs < hour) return `${Math.floor(diffMs / minute)} 分钟前`
  if (diffMs < day) return `${Math.floor(diffMs / hour)} 小时前`
  if (diffMs < 7 * day) return `${Math.floor(diffMs / day)} 天前`
  return date.toISOString().slice(0, 10)
}
