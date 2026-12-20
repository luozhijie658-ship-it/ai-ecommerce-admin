import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { useState } from "react"
import { toast } from "sonner"
import { type OrderDetail, type OrderPublic, OrdersService } from "@/client"
import { money, showError, time } from "@/components/Automation/common"
import { QueryState } from "@/components/Automation/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { LoadingButton } from "@/components/ui/loading-button"

export const sources = {
  manual: "手动下单",
  external_sync: "外部同步（模拟）",
} satisfies Record<OrderPublic["source"], string>

export const statuses = {
  pending: "待付款",
  paid: "已付款",
  shipped: "已发货",
  completed: "已完成",
  canceled: "已取消",
} satisfies Record<OrderPublic["status"], string>

export function OrderStatus({ status }: { status: OrderPublic["status"] }) {
  return (
    <Badge
      variant={
        status === "canceled"
          ? "outline"
          : status === "pending"
            ? "secondary"
            : "default"
      }
    >
      {statuses[status]}
    </Badge>
  )
}

const actions = {
  pending: { next: "paid", label: "确认付款" },
  paid: { next: "shipped", label: "确认发货" },
  shipped: { next: "completed", label: "确认完成" },
} as const

// Cancellations return only reversal entries. A subsequent GET includes the full ledger.
function restored(order: OrderDetail) {
  const entries = order.inventory_logs.filter(
    (log) => log.kind === "order_canceled",
  )
  return (
    order.status === "canceled" &&
    entries.length === order.items.length &&
    order.items.every(({ product_id, quantity }) =>
      entries.some(
        (log) =>
          log.order_id === order.id &&
          log.product_ref === product_id &&
          log.delta === quantity &&
          log.quantity_after - log.quantity_before === quantity,
      ),
    )
  )
}

function Actions({ order }: { order: OrderDetail }) {
  const client = useQueryClient()
  const [confirming, setConfirming] = useState(false)
  const path = { order_id: order.id }
  const update = useMutation({
    mutationFn: async (status: OrderPublic["status"]) => {
      if (status === "canceled") {
        const { data } = await OrdersService.cancelOrder({ path })
        if (restored(data))
          toast.success("订单已取消，退回库存与订单数量一致。")
        else toast.warning("未能核实库存回滚，请核对库存流水。")
      } else {
        const { data } = await OrdersService.advanceOrder({
          path,
          body: {
            status,
            expected_status: order.status,
            expected_version: order.version,
          },
        })
        toast.success(`订单${statuses[data.status]}`)
      }
    },
    onError: showError,
    onSettled: async (_, _error, status) => {
      setConfirming(false)
      if (status === "canceled")
        client.invalidateQueries({ queryKey: ["inventory"] })
      await client.invalidateQueries({ queryKey: ["orders"] })
    },
  })
  if (order.status === "completed" || order.status === "canceled") return null
  const action = actions[order.status]
  return confirming ? (
    <div className="space-y-3 rounded-lg border p-4">
      <p>
        确定取消此订单吗？每件商品将按下单数量退回可售库存，取消后无法恢复。
      </p>
      <DialogFooter>
        <Button
          variant="outline"
          disabled={update.isPending}
          onClick={() => setConfirming(false)}
        >
          保留订单
        </Button>
        <LoadingButton
          variant="destructive"
          loading={update.isPending}
          onClick={() => update.mutate("canceled")}
        >
          确认取消
        </LoadingButton>
      </DialogFooter>
    </div>
  ) : (
    <DialogFooter>
      {(order.status === "pending" || order.status === "paid") && (
        <Button
          variant="outline"
          disabled={update.isPending}
          onClick={() => setConfirming(true)}
        >
          取消订单
        </Button>
      )}
      <LoadingButton
        loading={update.isPending}
        onClick={() => update.mutate(action.next)}
      >
        {action.label}
      </LoadingButton>
    </DialogFooter>
  )
}

function Contents({ order }: { order: OrderDetail }) {
  const timeline = [
    ["创建", order.created_at],
    ["付款", order.paid_at],
    ["发货", order.shipped_at],
    ["完成", order.completed_at],
    ["取消", order.canceled_at],
  ]
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <OrderStatus status={order.status} />
        <span className="break-all">
          {sources[order.source]} {order.external_order_id}
        </span>
        <span className="ml-auto font-semibold tabular-nums">
          合计 {money(order.total_amount)}
        </span>
      </div>
      <div className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
        {timeline.map(
          ([label, value]) =>
            value && (
              <span key={label}>
                {label} {time(value)}
              </span>
            ),
        )}
      </div>
      <div className="flex items-center justify-between">
        <h3 className="font-medium">商品明细与库存变动</h3>
        <Link
          className="text-primary hover:underline"
          to="/inventory"
          search={{ tab: "logs", orderId: order.id }}
        >
          查看全部流水
        </Link>
      </div>
      <ul className="divide-y rounded-lg border">
        {order.items.map((item) => (
          <li className="space-y-1.5 p-3" key={item.product_id}>
            <div className="flex items-start justify-between gap-3 font-medium">
              <span className="break-all">{item.product_name}</span>
              <span className="shrink-0 tabular-nums">
                {money(item.line_total)}
              </span>
            </div>
            <p>
              {money(item.unit_price)} × {item.quantity}
            </p>
            {order.inventory_logs
              .filter((entry) => entry.product_ref === item.product_id)
              .map((log) => (
                <p
                  key={log.id}
                  className="text-xs text-muted-foreground tabular-nums"
                >
                  {log.kind === "order_created" ? "下单扣减" : "取消退回"}{" "}
                  {log.quantity_before} → {log.quantity_after}（
                  {log.delta > 0 && "+"}
                  {log.delta}）
                </p>
              ))}
          </li>
        ))}
      </ul>
      {order.status === "canceled" &&
        (restored(order) ? (
          <p className="text-teal-700 dark:text-teal-300">
            库存已退回，回滚流水与订单数量一致。
          </p>
        ) : (
          <p className="text-destructive" role="alert">
            无法核实全部退回数量，请核对库存流水。
          </p>
        ))}
      <Actions key={order.version} order={order} />
    </>
  )
}

export function OrderDetails({
  id,
  onClose,
}: {
  id: string
  onClose: () => void
}) {
  const detail = useQuery({
    queryKey: ["orders", "detail", id],
    queryFn: async ({ signal }) =>
      (await OrdersService.readOrder({ path: { order_id: id }, signal })).data,
  })
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto text-sm sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>订单详情</DialogTitle>
          <DialogDescription className="break-all">
            {detail.data?.order_no ?? id}
          </DialogDescription>
        </DialogHeader>
        <QueryState query={detail}>
          {detail.data && <Contents order={detail.data} />}
        </QueryState>
      </DialogContent>
    </Dialog>
  )
}
