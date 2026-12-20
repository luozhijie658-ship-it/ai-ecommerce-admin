import { useQuery } from "@tanstack/react-query"
import { History, RefreshCw } from "lucide-react"
import { useState } from "react"
import { z } from "zod"
import { type QueueEntry, ReviewsService } from "@/client"
import { time } from "@/components/Automation/common"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { metrics } from "@/components/Comparison/PriceSummary"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import useAuth from "@/hooks/useAuth"
import { cn } from "@/lib/utils"
import { QuoteStatus, ReviewDialog } from "./ReviewDialog"
import { HistoryDialog } from "./ReviewHistory"

const pageSize = 10
const fields = [
  ["q", "商品名称", 255],
  ["category", "类目", 100],
  ["source_platform", "来源平台", 100],
  ["productId", "商品 ID", 36],
] as const
type Filters = Partial<Record<(typeof fields)[number][0], string>>

export function ReviewQueue({
  filters,
  onSearch,
}: {
  filters: Filters
  onSearch: (values: Filters) => void
}) {
  const { user } = useAuth()
  const admin = user?.role === "admin"
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<QueueEntry>()
  const [history, setHistory] = useState<string>()
  const [lastId, setLastId] = useState(filters.productId ?? "")
  const [invalidId, setInvalidId] = useState(false)
  const { productId, ...params } = filters
  const query = {
    ...params,
    product_id: productId,
    skip: (page - 1) * pageSize,
    limit: pageSize,
  }
  const queue = useQuery({
    queryKey: ["reviews", "queue", query],
    queryFn: async ({ signal }) =>
      (await ReviewsService.readReviewQueue({ query, signal })).data,
    refetchInterval: ({ state }) =>
      !state.error &&
      state.data?.data.some((item) => item.comparison.active_run_id)
        ? 1500
        : false,
  })

  return (
    <div className="space-y-6" lang="zh-CN">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">人工审核</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            按提交时间从早到晚显示待审商品。比价预警仅供参考。
          </p>
        </div>
        <div className="flex gap-2">
          <Button variant="outline" onClick={() => setHistory(lastId)}>
            <History />
            审核历史
          </Button>
          <Button
            variant="outline"
            disabled={queue.isFetching}
            onClick={() => queue.refetch()}
          >
            <RefreshCw
              className={queue.isFetching ? "animate-spin" : undefined}
            />
            刷新队列
          </Button>
        </div>
      </div>
      <form
        aria-label="搜索待审商品"
        className="grid grid-cols-2 gap-3 lg:flex lg:flex-wrap"
        onSubmit={(event) => {
          event.preventDefault()
          const form = new FormData(event.currentTarget)
          const values: Filters = {}
          for (const [field] of fields) {
            const value = form.get(field)?.toString().trim()
            if (value) values[field] = value
          }
          if (
            values.productId &&
            !z.guid().safeParse(values.productId).success
          ) {
            setInvalidId(true)
            return
          }
          setPage(1)
          onSearch(values)
        }}
        onReset={() => {
          setInvalidId(false)
          setPage(1)
          onSearch({})
        }}
      >
        {fields.map(([field, label, maxLength]) => (
          <Input
            key={field}
            className={
              field === "q" || field === "productId" ? "lg:flex-1" : "lg:w-28"
            }
            type="search"
            aria-label={label}
            name={field}
            placeholder={label}
            maxLength={maxLength}
            defaultValue={filters[field]}
            aria-invalid={field === "productId" && invalidId}
            onChange={() => setInvalidId(false)}
          />
        ))}
        <Button type="submit" variant="secondary">
          搜索
        </Button>
        <Button type="reset" variant="outline">
          重置
        </Button>
        {invalidId && (
          <p
            role="alert"
            className="col-span-2 w-full text-sm text-destructive"
          >
            请输入完整的商品 UUID。
          </p>
        )}
      </form>
      <QueryState
        query={queue}
        empty={
          queue.data?.count === 0
            ? Object.values(filters).some(Boolean)
              ? "没有匹配的待审商品"
              : "暂无待审核商品"
            : undefined
        }
      >
        <Table aria-label="待审核队列">
          <TableHeader className="max-xl:sr-only">
            <TableRow>
              <TableHead>商品 / 提交时间</TableHead>
              {["我方售价", "竞品最低价", "竞品最高价", "价差", "价差比例"].map(
                (label) => (
                  <TableHead key={label} className="px-2 text-right">
                    {label}
                  </TableHead>
                ),
              )}
              <TableHead>比价预警 / 刷新时间</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {queue.data?.data.map((entry) => (
              <TableRow
                key={entry.queue_id}
                className="max-xl:grid max-xl:grid-cols-2 max-xl:items-center max-xl:gap-3 max-xl:p-4 max-xl:[&>td]:p-0"
              >
                <TableCell className="min-w-0">
                  <p
                    className="truncate font-medium xl:w-36 2xl:w-56"
                    title={entry.name}
                  >
                    {entry.name}
                  </p>
                  <time
                    className="mt-1 block text-xs text-muted-foreground"
                    dateTime={entry.submitted_at}
                  >
                    {time(entry.submitted_at)}
                  </time>
                </TableCell>
                {metrics({
                  ...entry.comparison,
                  sale_price: entry.sale_price,
                }).map(([label, value], index) => (
                  <TableCell
                    key={label}
                    className={cn(
                      "px-2 tabular-nums xl:text-right",
                      index % 2 === 0 && "max-xl:text-right",
                      index === 0 && "font-semibold",
                      index >= 3 &&
                        entry.comparison.low_price_alert &&
                        "text-rose-700 dark:text-rose-300",
                    )}
                  >
                    <span className="block text-xs font-normal text-muted-foreground xl:hidden">
                      {label}
                    </span>
                    {value}
                  </TableCell>
                ))}
                <TableCell className="max-xl:col-span-2">
                  <QuoteStatus summary={entry.comparison} />
                </TableCell>
                <TableCell className="max-xl:col-span-2">
                  <div className="flex justify-end gap-1">
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setHistory(entry.product_id)}
                    >
                      历史
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setLastId(entry.product_id)
                        setSelected(entry)
                      }}
                    >
                      {admin ? "审核" : "查看详情"}
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Pagination
          label="审核队列分页"
          page={page}
          pageSize={pageSize}
          count={queue.data?.count ?? 0}
          onChange={setPage}
        />
      </QueryState>
      {selected && (
        <ReviewDialog
          entry={selected}
          admin={admin}
          onClose={() => setSelected(undefined)}
        />
      )}
      {history !== undefined && (
        <HistoryDialog
          initialId={history}
          onClose={() => setHistory(undefined)}
        />
      )}
    </div>
  )
}
