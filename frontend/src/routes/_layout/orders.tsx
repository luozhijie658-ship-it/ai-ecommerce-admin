import { useQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { Plus, RefreshCw } from "lucide-react"
import { useState } from "react"
import { z } from "zod"
import { type OrderPublic, OrdersService } from "@/client"
import { money, time } from "@/components/Automation/common"
import { dateRange } from "@/components/Automation/dateRange"
import { FilterSelect } from "@/components/Automation/FilterSelect"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { CreateOrder } from "@/components/Orders/CreateOrder"
import {
  OrderDetails,
  OrderStatus,
  sources,
  statuses,
} from "@/components/Orders/OrderDetails"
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
import { BRAND_NAME } from "@/lib/brand"

export const Route = createFileRoute("/_layout/orders")({
  component: Orders,
  validateSearch: z.object({ orderId: z.guid().optional().catch(undefined) }),
  head: () => ({ meta: [{ title: `订单管理 · ${BRAND_NAME}` }] }),
})

type Filters = Partial<Pick<OrderPublic, "source" | "status">> & {
  start?: string
  end?: string
}

const limit = 10

function Orders() {
  const { orderId } = Route.useSearch()
  const navigate = Route.useNavigate()
  const [creating, setCreating] = useState(false)
  const [page, setPage] = useState(1)
  const [filters, setFilters] = useState<Filters>({})
  const { source, status, start, end } = filters
  const { from, to, invalid } = dateRange(start, end)
  function apply(next: Filters) {
    setPage(1)
    setFilters(next)
  }
  const query = { source, status, from, to, skip: (page - 1) * limit, limit }
  const orders = useQuery({
    queryKey: ["orders", "list", query],
    queryFn: async ({ signal }) =>
      (await OrdersService.readOrders({ query, signal })).data,
    enabled: !invalid,
  })
  return (
    <div className="space-y-6" lang="zh-CN">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">订单管理</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            创建订单时扣减可售库存。在订单详情中确认付款、发货、完成或取消订单。
          </p>
        </div>
        <Button onClick={() => setCreating(true)}>
          <Plus />
          创建订单
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <FilterSelect
          label="订单状态"
          all="全部状态"
          options={statuses}
          value={status}
          onChange={(status) => apply({ ...filters, status })}
        />
        <FilterSelect
          label="订单来源"
          all="全部来源"
          options={sources}
          value={source}
          onChange={(source) => apply({ ...filters, source })}
        />
        <Input
          aria-label="下单开始日期"
          type="date"
          className="w-auto"
          max={end || "9999-12-30"}
          value={start ?? ""}
          onChange={(e) => apply({ ...filters, start: e.target.value })}
        />
        <span className="text-sm text-muted-foreground">至</span>
        <Input
          aria-label="下单结束日期"
          type="date"
          className="w-auto"
          min={start}
          max="9999-12-30"
          value={end ?? ""}
          onChange={(e) => apply({ ...filters, end: e.target.value })}
        />
        <Button variant="outline" onClick={() => apply({})}>
          重置
        </Button>
        <Button
          className="ml-auto"
          variant="outline"
          disabled={!!invalid || orders.isFetching}
          onClick={() => orders.refetch()}
        >
          <RefreshCw />
          刷新订单
        </Button>
      </div>
      {invalid ? (
        <p role="alert" className="text-sm text-destructive">
          请检查下单日期范围。
        </p>
      ) : (
        <QueryState
          query={orders}
          empty={orders.data?.count === 0 ? "暂无符合条件的订单" : undefined}
        >
          <Table aria-label="订单列表">
            <TableHeader className="max-lg:sr-only">
              <TableRow>
                <TableHead>订单号 / 下单时间</TableHead>
                <TableHead>来源 / 外部订单号</TableHead>
                <TableHead>订单金额</TableHead>
                <TableHead>状态</TableHead>
                <TableHead className="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {orders.data?.data.map((order) => (
                <TableRow
                  key={order.id}
                  className="max-lg:grid max-lg:grid-cols-[1fr_auto] max-lg:items-center max-lg:gap-3 max-lg:p-4 max-lg:[&>td]:p-0"
                >
                  <TableCell className="min-w-0">
                    <p className="break-all whitespace-normal font-medium">
                      {order.order_no}
                    </p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {time(order.created_at)}
                    </p>
                  </TableCell>
                  <TableCell className="min-w-0 max-lg:row-start-2 lg:max-w-48">
                    {sources[order.source]}
                    {order.external_order_id && (
                      <p className="mt-1 break-all whitespace-normal text-xs text-muted-foreground">
                        {order.external_order_id}
                      </p>
                    )}
                  </TableCell>
                  <TableCell className="tabular-nums max-lg:row-start-3">
                    {money(order.total_amount)}
                  </TableCell>
                  <TableCell className="max-lg:text-right">
                    <OrderStatus status={order.status} />
                  </TableCell>
                  <TableCell className="text-right max-lg:col-start-2 max-lg:row-start-3">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() =>
                        navigate({ search: { orderId: order.id } })
                      }
                    >
                      订单详情
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Pagination
            label="订单分页"
            count={orders.data?.count ?? 0}
            page={page}
            pageSize={limit}
            onChange={setPage}
          />
        </QueryState>
      )}
      {creating && (
        <CreateOrder
          onClose={() => setCreating(false)}
          onCreated={(id) => {
            apply({})
            setCreating(false)
            navigate({ search: { orderId: id } })
          }}
        />
      )}
      {orderId && (
        <OrderDetails
          key={orderId}
          id={orderId}
          onClose={() => navigate({ search: {}, replace: true })}
        />
      )}
    </div>
  )
}
