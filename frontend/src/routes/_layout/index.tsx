import { useIsFetching, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { ClipboardCheck, Headset, PackageOpen, RefreshCw } from "lucide-react"
import { DashboardService } from "@/client"
import { QueryState } from "@/components/Automation/QueryState"
import { OrderTrend } from "@/components/Dashboard/OrderTrend"
import { Summary, UpdatedAt } from "@/components/Dashboard/Summary"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { BRAND_NAME } from "@/lib/brand"

export const Route = createFileRoute("/_layout/")({
  component: Dashboard,
  head: () => ({ meta: [{ title: `经营数据看板 · ${BRAND_NAME}` }] }),
})

function QuickActions() {
  const client = useQueryClient()
  const refreshing = useIsFetching({ queryKey: ["dashboard"] }) > 0
  return (
    <div className="flex flex-wrap items-center gap-2 max-sm:gap-1.5 max-sm:[&_a]:px-2 max-sm:[&_a]:text-xs @max-[20rem]:[&_a_svg]:hidden">
      <Button variant="outline" asChild>
        <Link to="/reviews">
          <ClipboardCheck className="text-primary" />
          待审核
        </Link>
      </Button>
      <Button variant="outline" asChild>
        <Link to="/inventory" search={{ tab: "alerts" }}>
          <PackageOpen className="text-amber-600 dark:text-amber-400" />
          低库存告警
        </Link>
      </Button>
      <Button asChild>
        <Link to="/support">
          <Headset />
          AI 客服
        </Link>
      </Button>
      <Button
        aria-label="刷新数据"
        title="刷新数据"
        variant="outline"
        size="icon"
        disabled={refreshing}
        onClick={() => client.invalidateQueries({ queryKey: ["dashboard"] })}
      >
        <RefreshCw className={refreshing ? "animate-spin" : undefined} />
      </Button>
    </div>
  )
}

function Dashboard() {
  const { user } = Route.useRouteContext()
  const summary = useQuery({
    queryKey: ["dashboard", "summary"],
    queryFn: async ({ signal }) =>
      (await DashboardService.readSummary({ signal })).data,
    retry: false,
  })

  return (
    <div className="space-y-5 tabular-nums @container">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">
            经营数据看板
          </h1>
          <p className="mt-1.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted-foreground">
            <span className="max-w-52 truncate">
              欢迎回来，
              {user.full_name || (user.role === "admin" ? "管理员" : "运营")}
            </span>
            {summary.isSuccess && (
              <>
                <span aria-hidden="true" className="hidden @xs:inline">
                  ·
                </span>
                <UpdatedAt value={summary.data.as_of} />
              </>
            )}
          </p>
        </div>
        <QuickActions />
      </div>
      <div className="grid grid-cols-1 gap-4 @4xl:grid-cols-3 @5xl:gap-5">
        <section
          aria-label="经营汇总"
          className="contents [&>[role=alert]]:col-span-full"
        >
          <QueryState
            query={summary}
            loading={
              <div
                role="status"
                aria-label="正在加载经营汇总"
                className="col-span-full grid grid-cols-2 gap-4 @3xl:grid-cols-4"
              >
                {["gmv", "orders", "comparison", "inventory"].map((key) => (
                  <Skeleton key={key} className="h-36 rounded-xl" />
                ))}
              </div>
            }
          >
            {summary.isSuccess && <Summary data={summary.data} />}
          </QueryState>
        </section>
        <OrderTrend />
      </div>
    </div>
  )
}
