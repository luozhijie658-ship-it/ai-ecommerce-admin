import {
  type UseQueryResult,
  useQueries,
  useQuery,
} from "@tanstack/react-query"
import { RefreshCw, Search } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import {
  type ComparisonSummary,
  type ProductPublic,
  ProductsService,
} from "@/client"
import {
  automationError,
  providers,
  time,
} from "@/components/Automation/common"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { ProductDialog } from "@/components/Products/ProductDialog"
import { ProductImage } from "@/components/Products/ProductImage"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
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
import {
  summaryQuery,
  useComparisonRun,
  useRefreshComparison,
} from "./comparison"
import { Flags, metrics, quoteStatus } from "./PriceSummary"

const pageSize = 10

export function Overview() {
  const { user } = useAuth()
  const [search, setSearch] = useState("")
  const [q, setQuery] = useState("")
  const [page, setPage] = useState(1)
  const [detail, setDetail] = useState<string>()
  const [selected, setSelected] = useState<string[]>([])
  const [submitting, setSubmitting] = useState(false)
  const [failures, setFailures] = useState<string[]>([])
  const query = {
    q: q || undefined,
    skip: (page - 1) * pageSize,
    limit: pageSize,
  }
  const list = useQuery({
    queryKey: ["products", "list", query],
    queryFn: async ({ signal }) =>
      (await ProductsService.readProducts({ query, signal })).data,
  })
  const products = list.data?.data ?? []
  const summaries = useQueries({
    queries: products.map((product) => summaryQuery(product.id)),
  })
  const refresh = useRefreshComparison()
  const locked = submitting || refresh.isPending
  const eligible = products.filter(
    (_, index) =>
      summaries[index].isSuccess && !summaries[index].data?.active_run_id,
  )
  const chosen = eligible.filter((product) => selected.includes(product.id))

  function goTo(next: number) {
    setPage(next)
    setSelected([])
    setFailures([])
  }

  async function submitBatch() {
    setSubmitting(true)
    setFailures([])
    const errors: string[] = []
    // The API accepts one product per request. Bound concurrency and isolate conflicts.
    try {
      for (let index = 0; index < chosen.length; index += 3) {
        await Promise.all(
          chosen.slice(index, index + 3).map(async (product) => {
            try {
              await refresh.mutateAsync({ id: product.id, batch: true })
            } catch (error) {
              errors.push(`${product.name} · ${automationError(error)}`)
            }
          }),
        )
      }
      const queued = chosen.length - errors.length
      if (queued) toast.success(`已提交 ${queued} 件商品的比价请求`)
      setFailures(errors)
      setSelected([])
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="space-y-6" lang="zh-CN">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">自动比价</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            对比我方售价与竞品最低价。正差表示我方更贵，异常报价不计入汇总。
          </p>
        </div>
        <div className="flex items-center gap-4">
          <label
            htmlFor="comparison-select-page"
            className="flex items-center gap-2 text-sm"
          >
            <Checkbox
              id="comparison-select-page"
              aria-label="全选本页可刷新商品"
              disabled={
                locked ||
                !eligible.length ||
                summaries.some((item) => item.isPending)
              }
              checked={
                chosen.length === 0
                  ? false
                  : chosen.length === eligible.length
                    ? true
                    : "indeterminate"
              }
              onCheckedChange={(checked) =>
                setSelected(checked ? eligible.map((item) => item.id) : [])
              }
            />
            全选本页
          </label>
          <Button disabled={!chosen.length || locked} onClick={submitBatch}>
            <RefreshCw className={submitting ? "animate-spin" : undefined} />
            批量刷新{chosen.length ? `（${chosen.length}）` : ""}
          </Button>
        </div>
      </div>
      <form
        aria-label="搜索比价商品"
        className="flex gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          setQuery(search.trim())
          goTo(1)
        }}
      >
        <div className="relative flex-1 sm:max-w-sm">
          <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-muted-foreground" />
          <Input
            type="search"
            aria-label="商品名称"
            placeholder="搜索商品名称"
            className="pl-9"
            maxLength={255}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </div>
        <Button disabled={submitting} variant="secondary" type="submit">
          搜索
        </Button>
        <Button
          disabled={submitting}
          type="button"
          variant="outline"
          onClick={() => {
            setSearch("")
            setQuery("")
            goTo(1)
          }}
        >
          重置
        </Button>
      </form>
      {failures.length > 0 && (
        <div
          role="alert"
          className="flex items-start justify-between gap-3 rounded-lg border border-destructive/40 p-3 text-sm"
        >
          <div className="min-w-0 break-all">
            <p className="font-medium text-destructive">
              {failures.length} 件商品未能提交比价
            </p>
            {failures.map((reason, index) => (
              <p key={index}>{reason}</p>
            ))}
          </div>
          <Button variant="ghost" size="sm" onClick={() => setFailures([])}>
            关闭
          </Button>
        </div>
      )}
      <QueryState
        query={list}
        empty={
          list.data?.count === 0
            ? q
              ? "没有匹配的商品"
              : "商品库暂无商品，请先录入商品。"
            : undefined
        }
      >
        <div className="space-y-4">
          <Table aria-label="商品比价总览">
            <TableHeader className="max-xl:sr-only">
              <TableRow>
                <TableHead className="w-10 pr-0">
                  <span className="sr-only">选择</span>
                </TableHead>
                <TableHead>商品 / 来源</TableHead>
                {[
                  "我方售价",
                  "竞品最低价",
                  "竞品最高价",
                  "价差",
                  "价差比例",
                ].map((label) => (
                  <TableHead key={label} className="px-2 text-right">
                    {label}
                  </TableHead>
                ))}
                <TableHead>报价状态 / 刷新时间</TableHead>
                <TableHead className="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {products.map((product, index) => (
                <OverviewRow
                  key={product.id}
                  product={product}
                  query={summaries[index]}
                  locked={locked}
                  onRefresh={() => refresh.mutate({ id: product.id })}
                  selected={chosen.some((item) => item.id === product.id)}
                  toggle={(checked) =>
                    setSelected((ids) =>
                      checked
                        ? [...ids, product.id]
                        : ids.filter((id) => id !== product.id),
                    )
                  }
                  open={() => setDetail(product.id)}
                />
              ))}
            </TableBody>
          </Table>
          <Pagination
            label="比价商品分页"
            disabled={submitting}
            count={list.data?.count ?? 0}
            page={page}
            pageSize={pageSize}
            onChange={goTo}
          />
        </div>
      </QueryState>
      {detail && (
        <ProductDialog
          id={detail}
          mode="comparison"
          admin={user?.role === "admin"}
          onClose={() => setDetail(undefined)}
        />
      )}
    </div>
  )
}

interface RowProps {
  product: ProductPublic
  query: UseQueryResult<ComparisonSummary>
  locked: boolean
  onRefresh: () => void
  selected: boolean
  toggle: (checked: boolean) => void
  open: () => void
}

function OverviewRow({
  product,
  query,
  locked,
  onRefresh,
  selected,
  toggle,
  open,
}: RowProps) {
  const summary = query.data
  const run = useComparisonRun(summary)
  const busy = Boolean(summary?.active_run_id)
  const disabled = busy || locked || !query.isSuccess
  return (
    <TableRow className="max-xl:grid max-xl:grid-cols-[auto_1fr_1fr] max-xl:items-center max-xl:gap-3 max-xl:p-4 max-xl:[&>td]:p-0">
      <TableCell className="pr-0">
        <Checkbox
          aria-label={`选择${product.name}`}
          disabled={disabled}
          checked={selected}
          onCheckedChange={(checked) => toggle(checked === true)}
        />
      </TableCell>
      <TableCell className="min-w-0 max-xl:col-span-2">
        <button
          type="button"
          className="flex w-full items-center gap-2 text-left hover:text-primary"
          onClick={open}
          disabled={locked}
        >
          <ProductImage
            src={product.image_url}
            alt=""
            className="size-10 rounded-lg border"
          />
          <span className="min-w-0 xl:w-24 2xl:w-40">
            <span className="block truncate font-medium" title={product.name}>
              {product.name}
            </span>
            <span
              className="mt-1 block truncate text-xs text-muted-foreground"
              aria-hidden="true"
            >
              {product.source_platform}
            </span>
          </span>
        </button>
      </TableCell>
      {query.isSuccess ? (
        <>
          {metrics(query.data).map(([label, value], index) => (
            <TableCell
              key={label}
              className={cn(
                "px-2 tabular-nums xl:text-right",
                index === 0
                  ? "font-semibold max-xl:col-span-2 max-xl:col-start-2"
                  : index % 2
                    ? "max-xl:col-start-2"
                    : "max-xl:text-right",
                index >= 3 &&
                  summary?.low_price_alert &&
                  "text-rose-700 dark:text-rose-300",
              )}
            >
              <span className="block text-xs font-normal text-muted-foreground xl:hidden">
                {label}
              </span>
              {value}
            </TableCell>
          ))}
          <TableCell className="max-xl:col-span-3">
            <div className="flex flex-wrap items-center gap-1 xl:flex-col xl:items-start">
              <Flags summary={query.data} />
              <span
                className={cn(
                  "text-xs text-muted-foreground",
                  query.data.run_status === "failed" && "text-destructive",
                )}
              >
                {providers[query.data.provider]} ·{" "}
                {busy ? "刷新中" : quoteStatus(query.data)}
              </span>
              {query.data.refreshed_at && (
                <span className="text-xs text-muted-foreground">
                  {time(query.data.refreshed_at)}
                </span>
              )}
              {run.isError && (
                <Button variant="link" size="sm" onClick={() => run.refetch()}>
                  重试读取进度
                </Button>
              )}
              {run.data?.error && (
                <span className="max-w-44 whitespace-normal text-xs text-destructive">
                  {run.data.error}
                </span>
              )}
            </div>
          </TableCell>
        </>
      ) : (
        <TableCell
          colSpan={6}
          className="text-center text-sm text-muted-foreground max-xl:col-span-3"
        >
          {query.isPending ? (
            <div role="status" className="flex items-center gap-4">
              <span className="sr-only">正在加载报价…</span>
              <Skeleton className="h-3 flex-1" />
              <Skeleton className="h-3 flex-1" />
              <Skeleton className="h-5 w-16 rounded-full" />
            </div>
          ) : (
            <>
              {automationError(query.error)}{" "}
              <Button
                variant="outline"
                size="sm"
                onClick={() => query.refetch()}
              >
                重试
              </Button>
            </>
          )}
        </TableCell>
      )}
      <TableCell className="max-xl:col-span-3">
        <div className="flex justify-end gap-1">
          <Button variant="ghost" size="sm" onClick={open} disabled={locked}>
            详情
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={disabled}
            onClick={onRefresh}
          >
            <RefreshCw className={busy ? "animate-spin" : undefined} />
            刷新
          </Button>
        </div>
      </TableCell>
    </TableRow>
  )
}
