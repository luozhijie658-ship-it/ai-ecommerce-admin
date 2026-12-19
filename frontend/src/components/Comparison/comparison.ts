import {
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { useEffect } from "react"
import { ComparisonService, type ComparisonSummary } from "@/client"
import { showError } from "@/components/Automation/common"

export function summaryQuery(productId: string) {
  return queryOptions({
    queryKey: ["comparison", productId, "summary"],
    queryFn: async ({ signal }) =>
      (
        await ComparisonService.readComparison({
          path: { product_id: productId },
          signal,
        })
      ).data,
  })
}

export function useRefreshComparison() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({ id }: { id: string; batch?: boolean }) =>
      (await ComparisonService.refreshComparison({ path: { product_id: id } }))
        .data,
    onSuccess: async ({ run_id }, { id }) => {
      const { queryKey } = summaryQuery(id)
      await client.cancelQueries({ queryKey })
      // Keep the previous quotes visible until this particular run finishes.
      client.setQueryData(
        queryKey,
        (previous) => previous && { ...previous, active_run_id: run_id },
      )
    },
    onError: (error, { id, batch }) => {
      if (!batch) showError(error)
      client.invalidateQueries({ queryKey: ["comparison", id] })
    },
  })
}

export function useComparisonRun(summary: ComparisonSummary | undefined) {
  const client = useQueryClient()
  const id = summary?.product_id
  const active = summary?.active_run_id
  // A failed batch may have no snapshots. Get the worker's reason from its run.
  const runId =
    active ?? (summary?.run_status === "failed" ? summary.run_id : null)
  const run = useQuery({
    queryKey: ["comparison", id, "run", runId],
    enabled: Boolean(id && runId),
    queryFn: async ({ signal }) =>
      (
        await ComparisonService.readComparisonRun({
          path: { product_id: id!, run_id: runId! },
          signal,
        })
      ).data,
    staleTime: Infinity,
    refetchInterval: ({ state }) => {
      const status = state.data?.status
      return !state.error && (status === "queued" || status === "running")
        ? 1200
        : false
    },
  })
  const status = run.data?.status
  useEffect(() => {
    if (
      !id ||
      !active ||
      !status ||
      status === "queued" ||
      status === "running"
    )
      return
    client.invalidateQueries(
      { queryKey: summaryQuery(id).queryKey },
      { cancelRefetch: false },
    )
    client.invalidateQueries(
      { queryKey: ["comparison", id, "history"] },
      { cancelRefetch: false },
    )
  }, [client, id, active, status])
  return run
}
