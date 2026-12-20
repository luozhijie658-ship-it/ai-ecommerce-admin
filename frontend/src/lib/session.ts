import {
  MutationCache,
  QueryCache,
  QueryClient,
  queryOptions,
} from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { toast } from "sonner"

import { type UserPublic, UsersService } from "@/client"

export const currentUserQuery = queryOptions({
  queryKey: ["currentUser"],
  queryFn: async ({ signal, client, queryKey }) => {
    const { data: user } = await UsersService.readUserMe({ signal })
    const previous = client.getQueryData<UserPublic>(queryKey)
    if (previous && (previous.role !== user.role || previous.id !== user.id)) {
      client.removeQueries({ queryKey: ["audit-logs"] })
      client.removeQueries({ queryKey: ["users"] })
      client.resetQueries({ queryKey: ["items"] })
    }
    return user
  },
  retry: false,
  staleTime: 30_000,
  refetchOnWindowFocus: "always",
})

export function clearSession() {
  localStorage.removeItem("access_token")
  queryClient.clear()
}

async function handleApiError(error: Error, checkingUser = false) {
  if (!isAxiosError(error) || !localStorage.getItem("access_token")) return
  const status = error.response?.status
  const detail = error.response?.data?.detail
  if (
    status === 401 ||
    (checkingUser && [400, 403, 404].includes(status ?? 0))
  ) {
    clearSession()
    window.location.replace("/login")
    return
  }
  if (checkingUser) return
  // A business 403 can mean a changed role or an expired token. Only /me
  // decides whether to end the session. Its own failures never re-enter here.
  if (
    status === 403 ||
    (status === 400 && detail === "Inactive user") ||
    (status === 404 && detail === "User not found")
  ) {
    try {
      await queryClient.fetchQuery({ ...currentUserQuery, staleTime: 0 })
      toast.error("没有权限执行此操作", { id: "access-denied" })
    } catch {
      if (localStorage.getItem("access_token")) {
        toast.error("暂时无法核实账号权限，请稍后重试")
      }
    }
  }
}

export const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error, query) =>
      handleApiError(error, query.queryKey[0] === currentUserQuery.queryKey[0]),
  }),
  mutationCache: new MutationCache({
    onError: (error) => handleApiError(error),
  }),
  defaultOptions: {
    queries: {
      retry: (failures, error) =>
        failures < 1 &&
        !(isAxiosError(error) && error.response && error.response.status < 500),
    },
  },
})
