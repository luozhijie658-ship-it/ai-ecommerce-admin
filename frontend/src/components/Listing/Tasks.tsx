import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { RefreshCw, RotateCcw } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { toast } from "sonner"
import { z } from "zod"
import { ListingService, type ListingTaskPublic } from "@/client"
import {
  platforms,
  providers,
  showError,
  time,
} from "@/components/Automation/common"
import { FilterSelect } from "@/components/Automation/FilterSelect"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { productQuery } from "@/components/Products/products"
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
import {
  active,
  refreshListing,
  statuses,
  useListingAvailability,
} from "./listing"
import { Result, Status, TaskDetails } from "./TaskDetails"

interface Identifiers {
  batchId?: string
  productId?: string
}

interface Props {
  ids: Identifiers
  onSearch: (ids: Identifiers) => void
}

export function Tasks({ ids, onSearch }: Props) {
  const client = useQueryClient()
  const [page, setPage] = useState(1)
  const [platform, setPlatform] = useState<ListingTaskPublic["platform"]>()
  const [provider, setProvider] = useState<ListingTaskPublic["provider"]>()
  const [status, setStatus] = useState<ListingTaskPublic["status"]>()
  const [detail, setDetail] = useState<string>()
  // A batch holds at most 100 tasks. Track every item in one request after submission.
  const limit = ids.batchId ? 100 : 10
  const query = {
    batch_id: ids.batchId,
    product_id: ids.productId,
    platform,
    provider,
    status,
    skip: (page - 1) * limit,
    limit,
  }
  const tasks = useQuery({
    queryKey: ["listing", "tasks", query],
    queryFn: async ({ signal }) =>
      (await ListingService.readTasks({ query, signal })).data,
    refetchInterval: ({ state }) =>
      !state.error && state.data?.data.some(active) ? 1500 : false,
  })

  const previous = useRef<ListingTaskPublic[]>([])
  useEffect(() => {
    const rows = tasks.data?.data
    if (!rows) return
    const running = new Set(rows.filter(active).map((task) => task.id))
    const finished = previous.current.filter((task) => !running.has(task.id))
    if (finished.length) {
      client.invalidateQueries({ queryKey: ["products", "list"] })
      // A large batch can finish one task per poll. Refresh only the rows
      // that changed, including tasks that left a queued/running filter.
      for (const task of finished) {
        client.invalidateQueries(productQuery(task.product_ref))
        client.invalidateQueries({
          queryKey: ["listing", "availability", task.product_ref],
        })
        client.invalidateQueries({ queryKey: ["listing", "task", task.id] })
        client.invalidateQueries({ queryKey: ["listing", "attempts", task.id] })
      }
    }
    previous.current = rows.filter(active)
  }, [client, tasks.data])

  const retry = useMutation({
    mutationFn: (task: ListingTaskPublic) =>
      ListingService.retryTask({
        path: { task_id: task.id },
        body: { failed_attempt_no: task.attempt_no },
      }),
    onSuccess: ({ data }, task) => {
      toast.success(`第 ${data.attempt_no} 次执行已排队`)
      if (status === "failed") {
        // The retried task just left this filter. Keep it visible and polling.
        setStatus(undefined)
        setPage(1)
        onSearch({ ...ids, batchId: task.batch_id })
      }
    },
    onError: showError,
    onSettled: () => refreshListing(client),
  })

  return (
    <div className="space-y-4">
      <form
        key={`${ids.batchId}-${ids.productId}`}
        className="flex flex-wrap gap-2"
        aria-label="筛选上架任务"
        onSubmit={(event) => {
          event.preventDefault()
          const fields = new FormData(event.currentTarget)
          const batchId = fields.get("batchId")?.toString().trim() || undefined
          const productId =
            fields.get("productId")?.toString().trim() || undefined
          if (
            [batchId, productId].some(
              (value) => value && !z.guid().safeParse(value).success,
            )
          ) {
            toast.error("批次 ID 和商品 ID 须为有效的 UUID")
            return
          }
          setPage(1)
          onSearch({ batchId, productId })
        }}
      >
        <Input
          type="search"
          aria-label="批次 ID"
          name="batchId"
          placeholder="批次 ID"
          className="min-w-52 flex-1"
          defaultValue={ids.batchId}
        />
        <Input
          type="search"
          aria-label="商品 ID"
          name="productId"
          placeholder="商品 ID"
          className="min-w-52 flex-1"
          defaultValue={ids.productId}
        />
        <Button type="submit" variant="secondary">
          搜索
        </Button>
        <Button
          type="reset"
          variant="outline"
          onClick={() => {
            setPage(1)
            setPlatform(undefined)
            setProvider(undefined)
            setStatus(undefined)
            onSearch({})
          }}
        >
          重置
        </Button>
      </form>
      <div className="flex flex-wrap gap-2">
        <FilterSelect
          label="目标平台"
          all="全部平台"
          options={platforms}
          value={platform}
          onChange={(next) => {
            setPage(1)
            setPlatform(next)
          }}
        />
        <FilterSelect
          label="上架方式"
          all="全部方式"
          options={providers}
          value={provider}
          onChange={(next) => {
            setPage(1)
            setProvider(next)
          }}
        />
        <FilterSelect
          label="任务状态"
          all="全部状态"
          options={statuses}
          value={status}
          onChange={(next) => {
            setPage(1)
            setStatus(next)
          }}
        />
        <Button
          className="ml-auto"
          variant="outline"
          disabled={tasks.isFetching}
          onClick={() => refreshListing(client)}
        >
          <RefreshCw />
          刷新任务
        </Button>
      </div>
      <QueryState
        query={tasks}
        empty={tasks.data?.count === 0 ? "暂无符合条件的上架任务" : undefined}
      >
        <Table aria-label="上架任务">
          <TableHeader className="max-xl:sr-only">
            <TableRow>
              <TableHead>商品 / 提交时间</TableHead>
              <TableHead>目标平台</TableHead>
              <TableHead>任务状态</TableHead>
              <TableHead>平台商品 ID / 执行结果</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {tasks.data?.data.map((task) => (
              <TaskRow
                key={task.id}
                task={task}
                disabled={retry.isPending}
                onRetry={() => retry.mutate(task)}
                onDetails={() => setDetail(task.id)}
              />
            ))}
          </TableBody>
        </Table>
        <Pagination
          label="上架任务分页"
          page={page}
          pageSize={limit}
          count={tasks.data?.count ?? 0}
          onChange={setPage}
        />
      </QueryState>
      {detail && (
        <TaskDetails id={detail} onClose={() => setDetail(undefined)} />
      )}
    </div>
  )
}

interface RowProps {
  task: ListingTaskPublic
  disabled: boolean
  onRetry: () => void
  onDetails: () => void
}

function TaskRow({ task, disabled, onRetry, onDetails }: RowProps) {
  const product = useQuery({
    ...productQuery(task.product_ref),
    enabled: !!task.product_id,
  })
  const current =
    task.product_id &&
    product.isSuccess &&
    product.data.status === "approved" &&
    product.data.version === task.approved_version
  const state = useListingAvailability(
    task.status === "failed" && current && product.data ? [product.data] : [],
  ).get(task.product_ref)
  const occupied = state?.occupyingTask
  const canRetry =
    state &&
    (!state.blocked ||
      (occupied?.id === task.id &&
        occupied.outcome_unknown &&
        occupied.attempt_no === task.attempt_no))
  const name = task.product_id
    ? (product.data?.name ?? task.product_ref)
    : "商品已删除"
  return (
    <TableRow className="max-xl:grid max-xl:grid-cols-[1fr_auto] max-xl:items-center max-xl:gap-3 max-xl:p-4 max-xl:[&>td]:p-0">
      <TableCell className="min-w-0 xl:max-w-52">
        <p className="truncate font-medium" title={name}>
          {name}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          {time(task.created_at)}
        </p>
      </TableCell>
      <TableCell className="max-xl:text-right">
        {platforms[task.platform]}{" "}
        <span className="text-xs text-muted-foreground">
          · {providers[task.provider]}
        </span>
      </TableCell>
      <TableCell>
        <Status attempt={task} />
        <span className="ml-2 text-xs text-muted-foreground xl:mt-1 xl:ml-0 xl:block">
          第 {task.attempt_no} 次
        </span>
      </TableCell>
      <TableCell className="max-xl:col-span-2 xl:max-w-60">
        <Result task={task} />
      </TableCell>
      <TableCell className="max-xl:col-start-2 max-xl:row-start-2">
        <div className="flex flex-wrap justify-end gap-1">
          <Button variant="ghost" size="sm" onClick={onDetails}>
            执行日志
          </Button>
          {task.status === "failed" && task.product_id && (
            <Button
              variant="outline"
              size="sm"
              disabled={!canRetry || disabled}
              onClick={onRetry}
              title={current ? state?.reason : "商品状态或审批版本已变化"}
            >
              <RotateCcw />
              重试
            </Button>
          )}
        </div>
      </TableCell>
    </TableRow>
  )
}
