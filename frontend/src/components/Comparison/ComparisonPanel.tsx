import { useQuery } from "@tanstack/react-query"
import { RefreshCw } from "lucide-react"
import type { ComparisonSummary } from "@/client"
import {
  money,
  platforms,
  providers,
  time,
} from "@/components/Automation/common"
import { QueryState } from "@/components/Automation/QueryState"
import { EmptyState } from "@/components/Common/EmptyState"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { cn } from "@/lib/utils"
import {
  summaryQuery,
  useComparisonRun,
  useRefreshComparison,
} from "./comparison"
import { History } from "./History"
import { Flags, PriceSummary, QuoteBadge, quoteStatus } from "./PriceSummary"
import { Targets } from "./Targets"

export function ComparisonPanel({
  productId,
  admin,
}: {
  productId: string
  admin: boolean
}) {
  const query = useQuery(summaryQuery(productId))
  const summary = query.data
  const refresh = useRefreshComparison()
  const run = useComparisonRun(summary)
  const busy = Boolean(summary?.active_run_id || refresh.isPending)

  return (
    <QueryState query={query}>
      {summary && (
        <div className="min-w-0 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="space-y-1.5">
              <div
                aria-live="polite"
                className="flex flex-wrap items-center gap-2 text-sm"
              >
                <span
                  className={cn(
                    summary.run_status === "failed" && "text-destructive",
                  )}
                >
                  {busy ? "刷新中" : quoteStatus(summary)}
                </span>
                <Flags summary={summary} />
              </div>
              <p className="text-xs text-muted-foreground">
                {providers[summary.provider]}报价 ·{" "}
                {summary.refreshed_at
                  ? `上次刷新 ${time(summary.refreshed_at)}`
                  : "尚未刷新"}
              </p>
            </div>
            <Button
              disabled={busy}
              onClick={() => refresh.mutate({ id: productId })}
            >
              <RefreshCw className={busy ? "animate-spin" : undefined} />
              刷新比价
            </Button>
          </div>
          {run.isError && (
            <p role="alert" className="text-sm text-destructive">
              执行记录读取失败{" "}
              <Button variant="outline" size="sm" onClick={() => run.refetch()}>
                重试
              </Button>
            </p>
          )}
          {run.data?.error && (
            <p role="alert" className="text-sm text-destructive">
              {run.data.error}
            </p>
          )}
          <PriceSummary summary={summary} />
          <p className="text-xs leading-relaxed text-muted-foreground">
            价差为我方售价减去竞品最低价，按竞品最低价计算比例，达到 10%
            时预警。与上次正常报价相比涨跌达到 50% 的报价标为异常，不计入汇总。
          </p>
          <Tabs defaultValue="quotes" className="gap-4">
            <TabsList aria-label="比价明细" className="max-sm:w-full">
              <TabsTrigger value="quotes">价格快照</TabsTrigger>
              <TabsTrigger value="targets">比价目标</TabsTrigger>
              <TabsTrigger value="history">价格历史</TabsTrigger>
            </TabsList>
            <TabsContent value="quotes">
              <Snapshots summary={summary} admin={admin} />
            </TabsContent>
            <TabsContent value="targets">
              <Targets productId={productId} admin={admin} busy={busy} />
            </TabsContent>
            <TabsContent value="history">
              <History productId={productId} />
            </TabsContent>
          </Tabs>
        </div>
      )}
    </QueryState>
  )
}

export function Snapshots({
  summary,
  admin,
}: {
  summary: ComparisonSummary
  admin: boolean
}) {
  if (!summary.quotes.length && summary.active_run_id)
    return (
      <div
        role="status"
        className="space-y-4 rounded-lg border p-5 text-sm text-muted-foreground"
      >
        正在采集各平台报价…
        <Skeleton className="h-3 w-2/3" />
        <Skeleton className="h-3 w-1/2" />
      </div>
    )
  if (!summary.quotes.length)
    return (
      <EmptyState
        title={
          summary.run_status === "failed"
            ? "本次采集失败，未生成价格快照。"
            : admin
              ? "请在「比价目标」中添加或启用同款商品，再刷新比价。"
              : "请确认已有启用的比价目标，或联系管理员添加目标。"
        }
      />
    )
  return (
    <Table aria-label="多平台价格快照">
      <TableHeader>
        <TableRow>
          {["平台 / SKU", "竞品价", "上次正常价", "结果", "采集时间"].map(
            (label) => (
              <TableHead key={label}>{label}</TableHead>
            ),
          )}
        </TableRow>
      </TableHeader>
      <TableBody>
        {summary.quotes.map((quote) => (
          <TableRow key={quote.target_id}>
            <TableCell>
              {platforms[quote.platform]}
              <div className="max-w-48 whitespace-normal break-all text-xs text-muted-foreground">
                {quote.external_sku}
              </div>
            </TableCell>
            <TableCell className="font-medium tabular-nums">
              {money(quote.price)}
            </TableCell>
            <TableCell className="tabular-nums">
              {money(quote.reference_price)}
            </TableCell>
            <TableCell>
              <QuoteBadge state={quote.state} />
              {quote.error && (
                <p className="mt-1 max-w-48 whitespace-normal text-xs text-destructive">
                  {quote.error}
                </p>
              )}
            </TableCell>
            <TableCell className="text-xs text-muted-foreground">
              {time(quote.checked_at)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
