export interface ApiError {
  code: string
  message: string
}

/**
 * 从响应里取出后端统一格式的错误信息 {code, message}。
 * 拿不到 JSON（例如网关返回 502 HTML）时，退回状态码文案。
 */
export async function formatApiError(response: Response): Promise<string> {
  try {
    const body = (await response.clone().json()) as Partial<ApiError>
    if (body?.message) return body.message
  } catch {
    // 非 JSON 响应，走下面的兜底
  }
  return `${response.status} ${response.statusText || '请求失败'}`
}
