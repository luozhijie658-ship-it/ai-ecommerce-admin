import { useIsFetching, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { RefreshCw } from "lucide-react"
import { DashboardService } from "@/client"
import { QueryState } from "@/components/Automation/QueryState"
import { OrderTrend } from "@/components/Dashboard/OrderTrend"
import { Summary, UpdatedAt } from "@/components/Dashboard/Summary"
import { Button } from "@/components/ui/button"

export const Route = createFileRoute("/_layout/")({
  component: Dashboard,
  head: () => ({ meta: [{ title: "经营数据看板 · 电商管理后台" }] }),
})

function Dashboard() {
  const client = useQueryClient()
  const summary = useQuery({
    queryKey: ["dashboard", "summary"],
    queryFn: async ({ signal }) =>
      (await DashboardService.readSummary({ signal })).data,
    retry: false,
  })
  const refreshing = useIsFetching({ queryKey: ["dashboard"] }) > 0

  return (
    <div className="space-y-5 tabular-nums @container" lang="zh-CN">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            经营数据看板
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            团队汇总
            {summary.isSuccess && (
              <>
                {" "}
                · <UpdatedAt value={summary.data.as_of} />
              </>
            )}
          </p>
        </div>
        <Button
          variant="outline"
          disabled={refreshing}
          onClick={() => client.invalidateQueries({ queryKey: ["dashboard"] })}
        >
          <RefreshCw className={refreshing ? "animate-spin" : undefined} />
          刷新数据
        </Button>
      </div>
      <section aria-label="经营汇总">
        <QueryState query={summary}>
          {summary.isSuccess && <Summary data={summary.data} />}
        </QueryState>
      </section>
      <OrderTrend />
    </div>
  )
}
