import {
  type QueryClient,
  queryOptions,
  useQueries,
  useQueryClient,
} from "@tanstack/react-query"
import { useEffect, useState } from "react"
import {
  type ListingAttemptPublic,
  type ListingCreate,
  ListingService,
  type ListingTaskPublic,
  type ProductPublic,
} from "@/client"
import { platforms } from "@/components/Automation/common"

export const statuses = {
  queued: "排队中",
  running: "执行中",
  succeeded: "成功",
  failed: "失败",
} satisfies Record<ListingAttemptPublic["status"], string>

export function active(task: ListingAttemptPublic) {
  return task.status === "queued" || task.status === "running"
}

export function refreshListing(client: QueryClient) {
  return Promise.all([
    client.invalidateQueries({ queryKey: ["products"] }),
    client.invalidateQueries({ queryKey: ["listing"] }),
  ])
}

export type Platform = ListingCreate["platform"]
export const platformIds = Object.keys(platforms) as Platform[]

interface Availability {
  blocked: boolean
  reason?: string
  occupyingTask?: ListingTaskPublic
  platforms: Platform[]
}

function availabilityQuery(productId: string) {
  return queryOptions({
    queryKey: ["listing", "availability", productId],
    // Tasks sort newest first. Each approval version has at most one per platform.
    queryFn: async ({ signal }) =>
      (
        await ListingService.readTasks({
          query: { product_id: productId, limit: platformIds.length },
          signal,
        })
      ).data.data,
    refetchInterval: ({ state }) =>
      !state.error && state.data?.some(active) ? 1500 : false,
  })
}

function availability(
  tasks: ListingTaskPublic[],
  product: ProductPublic,
): Availability {
  const current = tasks.filter(
    (task) => task.approved_version === product.version,
  )
  const occupied = tasks.find((task) => active(task) || task.outcome_unknown)
  if (occupied) {
    return {
      blocked: true,
      reason: occupied.outcome_unknown
        ? "上架结果待确认"
        : `上架任务${statuses[occupied.status]}`,
      occupyingTask: occupied,
      platforms: [],
    }
  }
  // A worker may have succeeded between fetching products and checking tasks.
  if (current.some((task) => task.status === "succeeded")) {
    return { blocked: true, reason: "已上架，正在更新商品", platforms: [] }
  }
  const allowed = platformIds.filter(
    (id) => !current.some((task) => task.platform === id),
  )
  return {
    blocked: false,
    reason: allowed.length ? undefined : "所有平台均已提交，请重试原任务",
    platforms: allowed,
  }
}

export function useListingAvailability(products: ProductPublic[]) {
  const client = useQueryClient()
  const approved = products.filter((product) => product.status === "approved")
  const queries = useQueries({
    queries: approved.map(({ id }) => availabilityQuery(id)),
  })
  const results = new Map<string, Availability>()
  let needsRefresh = false
  for (const [index, product] of approved.entries()) {
    const query = queries[index]
    if (query.isError) {
      results.set(product.id, {
        blocked: true,
        reason: "无法确认任务状态，请刷新",
        platforms: [],
      })
    } else if (query.data) {
      const state = availability(query.data, product)
      if (state.blocked && !state.occupyingTask) needsRefresh = true
      results.set(product.id, state)
    }
  }
  useEffect(() => {
    if (needsRefresh) client.invalidateQueries({ queryKey: ["products"] })
  }, [client, needsRefresh])
  return results
}

// A refreshed row must not silently carry a selection over to a new approval.
export function useListingSelection(products: ProductPublic[]) {
  const [selected, setSelected] = useState(new Map<string, number>())
  const availability = useListingAvailability(products)
  const approved = products.filter((p) => p.status === "approved")
  const eligible = approved.filter(
    (p) => availability.get(p.id)?.platforms.length,
  )
  const chosen = eligible.filter((p) => selected.get(p.id) === p.version)

  function selectAll(checked: boolean) {
    setSelected(new Map(checked ? eligible.map((p) => [p.id, p.version]) : []))
  }
  function select(product: ProductPublic, checked: boolean) {
    setSelected((previous) => {
      const next = new Map(previous)
      if (checked) next.set(product.id, product.version)
      else next.delete(product.id)
      return next
    })
  }
  return {
    availability,
    approved,
    chosen,
    canSelectAll: !!eligible.length && availability.size === approved.length,
    allChecked:
      chosen.length && chosen.length < eligible.length
        ? ("indeterminate" as const)
        : !!chosen.length,
    selectAll,
    select,
  }
}
