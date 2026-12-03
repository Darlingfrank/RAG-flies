import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import {
  assignUserRoles as sdkAssignUserRoles,
  createUser as sdkCreateUser,
  deleteUser as sdkDeleteUser,
  listUsers as sdkListUsers,
  updateUser as sdkUpdateUser,
} from '@/client/sdk.gen'
import type { AssignRolesRequest, UserCreate, UserUpdate } from '@/client/types.gen'
import { usersListKey } from '@/api/queryKeys'

export function useUsers(page = 1, pageSize = 20) {
  return useQuery({
    queryKey: usersListKey(page, pageSize),
    queryFn: async () =>
      (await sdkListUsers({ query: { page, page_size: pageSize } })).data,
  })
}

export function useCreateUserMutation() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (payload: UserCreate) =>
      (await sdkCreateUser({ body: payload })).data,
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['users'] })
    },
  })
}

export function useUpdateUserMutation() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({ userId, body }: { userId: string; body: UserUpdate }) =>
      (await sdkUpdateUser({ path: { user_id: userId }, body })).data,
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['users'] })
      // 改的是自己时，store 里的显示名 / 状态也要跟着刷新
      void client.invalidateQueries({ queryKey: ['auth', 'me'] })
    },
  })
}

export function useAssignUserRolesMutation() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({
      userId,
      body,
    }: {
      userId: string
      body: AssignRolesRequest
    }) => (await sdkAssignUserRoles({ path: { user_id: userId }, body })).data,
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['users'] })
      void client.invalidateQueries({ queryKey: ['auth', 'me'] })
    },
  })
}

export function useDeleteUserMutation() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (userId: string) =>
      await sdkDeleteUser({ path: { user_id: userId } }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['users'] })
    },
  })
}
