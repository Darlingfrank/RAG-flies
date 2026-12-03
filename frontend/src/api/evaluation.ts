/**
 * 评测（第 10 章）的 TanStack Query 封装。
 *
 * 列表/详情会自动轮询 `running` 状态的 run：后台执行器逐条写 item 并更新进度，
 * 前端只要按 5s 间隔重拉就能看到进度与状态变化，跑完自动停止轮询。
 *
 * 错误处理：hey-api 客户端默认 throwOnError=false，失败时返回 {error} 而 data 为
 * undefined。这里统一判 error 并抛出，避免查询静默变空、mutation 误报成功。
 */

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
  createEvaluationRun as sdkCreateEvaluationRun,
  deleteEvaluationRun as sdkDeleteEvaluationRun,
  getEvaluationRun as sdkGetEvaluationRun,
  listEvaluationDatasets as sdkListEvaluationDatasets,
  listEvaluationItems as sdkListEvaluationItems,
  listEvaluationRuns as sdkListEvaluationRuns,
  updateEvaluationItem as sdkUpdateEvaluationItem,
} from '@/client/sdk.gen'
import type {
  EvaluationItemRead,
  EvaluationItemUpdate,
  EvaluationRunRead,
} from '@/client/types.gen'
import {
  evaluationDatasetsKey,
  evaluationItemsKey,
  evaluationRunKey,
  evaluationRunsKey,
} from '@/api/queryKeys'
import { formatApiError } from '@/utils/errors'

type BadCaseCategory = NonNullable<EvaluationItemRead['bad_case_category']>

/** 轮询间隔：仅在有 running 记录时启用。 */
const RUNNING_POLL_MS = 5000

async function toErrorMessage(
  response: Response | undefined,
  fallback: string,
): Promise<string> {
  if (!response) return fallback
  return formatApiError(response)
}

export function useEvaluationDatasets() {
  return useQuery({
    queryKey: evaluationDatasetsKey,
    queryFn: async () => {
      const res = await sdkListEvaluationDatasets()
      if (res.error) {
        throw new Error(await toErrorMessage(res.response, '评测集列表加载失败'))
      }
      return res.data
    },
  })
}

export function useEvaluationRuns(page = 1, pageSize = 20) {
  return useQuery({
    queryKey: [...evaluationRunsKey, page, pageSize],
    queryFn: async () => {
      const res = await sdkListEvaluationRuns({
        query: { page, page_size: pageSize },
      })
      if (res.error) {
        throw new Error(await toErrorMessage(res.response, '评测列表加载失败'))
      }
      return res.data
    },
    // running 状态的 run 进度会变化，让列表自动刷新
    refetchInterval: (query) => {
      const items = query.state.data?.items ?? []
      return items.some((r) => r.status === 'running') ? RUNNING_POLL_MS : false
    },
  })
}

export function useEvaluationRun(runId: string | undefined) {
  return useQuery({
    queryKey: runId ? evaluationRunKey(runId) : ['evaluation-run', 'none'],
    enabled: Boolean(runId),
    queryFn: async () => {
      const res = await sdkGetEvaluationRun({ path: { run_id: runId! } })
      if (res.error) {
        throw new Error(await toErrorMessage(res.response, '评测详情加载失败'))
      }
      return res.data
    },
    refetchInterval: (query) => {
      const run = query.state.data as EvaluationRunRead | undefined
      return run?.status === 'running' ? RUNNING_POLL_MS : false
    },
  })
}

export function useEvaluationItems(
  runId: string | undefined,
  filters: {
    page: number
    pageSize: number
    badCaseOnly: boolean
    category: BadCaseCategory | null
  },
) {
  return useQuery({
    queryKey: runId
      ? evaluationItemsKey(runId, {
          badCaseOnly: filters.badCaseOnly,
          category: filters.category,
          page: filters.page,
        })
      : ['evaluation-items', 'none'],
    enabled: Boolean(runId),
    queryFn: async () => {
      const res = await sdkListEvaluationItems({
        path: { run_id: runId! },
        query: {
          page: filters.page,
          page_size: filters.pageSize,
          bad_case_only: filters.badCaseOnly,
          category: filters.category ?? undefined,
        },
      })
      if (res.error) {
        throw new Error(await toErrorMessage(res.response, 'case 列表加载失败'))
      }
      return res.data
    },
  })
}

export function useCreateEvaluationRun() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: { name: string; dataset_name: string }) => {
      const res = await sdkCreateEvaluationRun({ body })
      if (res.error) {
        throw new Error(await toErrorMessage(res.response, '创建评测失败'))
      }
      return res.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: evaluationRunsKey })
    },
  })
}

export function useDeleteEvaluationRun() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (runId: string) => {
      const res = await sdkDeleteEvaluationRun({ path: { run_id: runId } })
      if (res.error) {
        throw new Error(await toErrorMessage(res.response, '删除评测失败'))
      }
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: evaluationRunsKey })
    },
  })
}

export function useUpdateEvaluationItem(runId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (params: {
      itemId: string
      body: EvaluationItemUpdate
    }) => {
      const res = await sdkUpdateEvaluationItem({
        path: { item_id: params.itemId },
        body: params.body,
      })
      if (res.error) {
        throw new Error(await toErrorMessage(res.response, '更新归因失败'))
      }
      return res.data
    },
    onSuccess: () => {
      // items 列表的 query key 包含 filters，统一前缀 invalidate
      queryClient.invalidateQueries({ queryKey: ['evaluation-items', runId] })
      queryClient.invalidateQueries({ queryKey: evaluationRunKey(runId) })
    },
  })
}

export type { BadCaseCategory }
