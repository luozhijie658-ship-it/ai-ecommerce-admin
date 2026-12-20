import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { RefreshCw } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { type AlertPublic, InventoryService, type LogPublic } from "@/client"
import { showError, time } from "@/components/Automation/common"
import { FilterSelect } from "@/components/Automation/FilterSelect"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { productQuery } from "@/components/Products/products"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { type Dates, Search, type SearchProps } from "./Search"

const limit = 10
const kinds = {
  inbound: "入库",
  count_adjustment: "盘点调整",
  order_created: "订单扣减",
  order_canceled: "取消退回",
} satisfies Record<LogPublic["kind"], string>

const statuses = {
  open: "待确认",
  acknowledged: "已确认",
  resolved: "已解决",
} satisfies Record<AlertPublic["status"], string>

function ProductCell({ item }: { item: LogPublic | AlertPublic }) {
  const product = useQuery({
    ...productQuery(item.product_ref),
    enabled: !!item.product_id,
  })
  return (
    <TableCell className="min-w-0 whitespace-normal break-all max-xl:col-span-2 xl:max-w-56">
      <p className="font-medium">
        {item.product_id ? product.data?.name : "商品已删除"}
      </p>
      <p className="mt-1 text-xs text-muted-foreground">{item.product_ref}</p>
    </TableCell>
  )
}

function LogCells({ item }: { item: LogPublic }) {
  return (
    <>
      <TableCell>
        <p>{kinds[item.kind]}</p>
        <p className="mt-1 text-xs text-muted-foreground">
          {time(item.created_at)}
        </p>
      </TableCell>
      <TableCell className="tabular-nums max-xl:text-right">
        {item.quantity_before} → {item.quantity_after}
        <span
          className={
            item.delta > 0
              ? "text-emerald-700 dark:text-emerald-300"
              : "text-rose-700 dark:text-rose-300"
          }
        >
          {" "}
          ({item.delta > 0 ? "+" : ""}
          {item.delta})
        </span>
      </TableCell>
      <TableCell className="min-w-0 break-all whitespace-normal max-xl:col-span-2 xl:max-w-72">
        {item.note && <p className="mb-1">{item.note}</p>}
        <p className="text-xs text-muted-foreground">
          操作人　{item.actor_id ?? "—"}
        </p>
        {item.order_id && (
          <Link
            to="/orders"
            search={{ orderId: item.order_id }}
            className="text-xs text-primary hover:underline"
          >
            订单 ID　{item.order_id}
          </Link>
        )}
      </TableCell>
    </>
  )
}

export function History({
  tab,
  productId,
  orderId,
  onSearch,
}: SearchProps & { tab: "logs" | "alerts" }) {
  const logs = tab === "logs"
  const label = logs ? "库存流水" : "低库存告警"
  const client = useQueryClient()
  const [page, setPage] = useState(1)
  const [dates, setDates] = useState<Dates>({})
  const [kind, setKind] = useState<LogPublic["kind"]>()
  const [status, setStatus] = useState<AlertPublic["status"]>()
  const query = {
    product_id: productId,
    ...dates,
    skip: (page - 1) * limit,
    limit,
  }
  const history = useQuery({
    queryKey: ["inventory", tab, query, orderId, kind, status],
    queryFn: async ({ signal }) =>
      logs
        ? (
            await InventoryService.readLogs({
              query: { ...query, order_id: orderId, kind },
              signal,
            })
          ).data
        : (
            await InventoryService.readAlerts({
              query: { ...query, status },
              signal,
            })
          ).data,
  })
  const acknowledge = useMutation({
    mutationFn: (alert_id: string) =>
      InventoryService.acknowledgeAlert({ path: { alert_id } }),
    onSuccess: () => toast.success("已确认告警，库存恢复后自动解决"),
    onError: showError,
    onSettled: () => client.invalidateQueries({ queryKey: ["inventory"] }),
  })

  return (
    <div className="space-y-4">
      <Search
        productId={productId}
        orderId={orderId}
        showOrder={logs}
        onDates={setDates}
        onSearch={(ids) => {
          setPage(1)
          onSearch(ids)
        }}
        onReset={() => {
          setKind(undefined)
          setStatus(undefined)
        }}
      >
        <div className="flex w-full items-center justify-between gap-2">
          {logs ? (
            <FilterSelect
              label="流水类型"
              all="全部类型"
              options={kinds}
              value={kind}
              onChange={(value) => {
                setPage(1)
                setKind(value)
              }}
            />
          ) : (
            <FilterSelect
              label="告警状态"
              all="全部状态"
              options={statuses}
              value={status}
              onChange={(value) => {
                setPage(1)
                setStatus(value)
              }}
            />
          )}
          <Button
            type="button"
            variant="outline"
            disabled={history.isFetching}
            onClick={() => history.refetch()}
          >
            <RefreshCw />
            刷新
          </Button>
        </div>
      </Search>
      <QueryState
        query={history}
        empty={history.data?.count === 0 ? `暂无符合条件的${label}` : undefined}
      >
        <Table aria-label={label}>
          <TableHeader className="max-xl:sr-only">
            <TableRow>
              <TableHead>商品</TableHead>
              <TableHead>
                {logs ? "变动类型 / 时间" : "触发库存 / 阈值"}
              </TableHead>
              <TableHead>{logs ? "变动前 → 变动后" : "告警状态"}</TableHead>
              <TableHead>
                {logs ? "备注 / 操作人 / 订单" : "处理记录"}
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {history.data?.data.map((item: LogPublic | AlertPublic) => (
              <TableRow
                key={item.id}
                className="max-xl:grid max-xl:grid-cols-2 max-xl:items-center max-xl:gap-3 max-xl:p-4 max-xl:[&>td]:p-0"
              >
                <ProductCell item={item} />
                {"kind" in item ? (
                  <LogCells item={item} />
                ) : (
                  <>
                    <TableCell>
                      <p className="tabular-nums">
                        库存 {item.stock_at_trigger} / 阈值 {item.threshold}
                      </p>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {time(item.triggered_at)}
                      </p>
                    </TableCell>
                    <TableCell className="max-xl:text-right">
                      <Badge
                        variant={
                          item.status === "open" ? "destructive" : "secondary"
                        }
                      >
                        {statuses[item.status]}
                      </Badge>
                    </TableCell>
                    <TableCell className="min-w-0 whitespace-normal break-all text-xs text-muted-foreground max-xl:col-span-2">
                      {item.status === "open" && (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={acknowledge.isPending}
                          onClick={() => acknowledge.mutate(item.id)}
                        >
                          确认告警
                        </Button>
                      )}
                      {item.acknowledged_at && (
                        <p>确认于 {time(item.acknowledged_at)}</p>
                      )}
                      {item.acknowledged_by && (
                        <p>确认人　{item.acknowledged_by}</p>
                      )}
                      {item.resolved_at && (
                        <p>解决于 {time(item.resolved_at)}</p>
                      )}
                    </TableCell>
                  </>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Pagination
          label={`${label}分页`}
          page={page}
          pageSize={limit}
          count={history.data?.count ?? 0}
          onChange={setPage}
        />
      </QueryState>
    </div>
  )
}
