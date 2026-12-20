import {
  ChartNoAxesCombined,
  type LucideIcon,
  PackageOpen,
  ShoppingBag,
  Wallet,
} from "lucide-react"
import type {
  app__dashboard__Summary as DashboardSummary,
  ProductsByStatus,
} from "@/client"
import { money, providers } from "@/components/Automation/common"
import { statuses } from "@/components/Products/products"
import { Card } from "@/components/ui/card"
import { cn } from "@/lib/utils"

export function UpdatedAt({ value }: { value: string }) {
  return (
    <time dateTime={value}>
      更新于 {new Date(value).toISOString().slice(0, 19).replace("T", " ")} UTC
    </time>
  )
}

const colors = {
  listed: "bg-emerald-500",
  approved: "bg-sky-500",
  pending_review: "bg-amber-500",
  rejected: "bg-rose-500",
  delisted: "bg-slate-400",
} satisfies Record<keyof ProductsByStatus, string>
const states = Object.keys(colors) as (keyof ProductsByStatus)[]

function Distribution({ counts }: { counts: ProductsByStatus }) {
  const total = states.reduce((sum, status) => sum + counts[status], 0)
  return (
    <Card className="gap-4 p-4 @2xl:p-5">
      <h2 className="flex items-center justify-between gap-2 font-semibold">
        商品状态分布{" "}
        <span className="text-sm font-normal text-muted-foreground">
          共 {total} 件
        </span>
      </h2>
      <div
        aria-hidden="true"
        className="flex h-2.5 overflow-hidden rounded-full bg-muted"
      >
        {states.map((status) => (
          <span
            key={status}
            className={colors[status]}
            style={{ flexGrow: counts[status] }}
          />
        ))}
      </div>
      <dl className="grid grid-cols-2 gap-x-5 gap-y-2 text-sm">
        {states.map((status) => (
          <div key={status} className="flex items-center justify-between gap-2">
            <dt className="flex items-center gap-1.5 text-muted-foreground">
              <span className={cn("size-2 rounded-full", colors[status])} />
              {statuses[status].label}
            </dt>
            <dd className="font-medium">{counts[status]}</dd>
          </div>
        ))}
      </dl>
    </Card>
  )
}

function Metric({
  label,
  value,
  hint,
  icon: Icon,
  warning,
}: {
  label: string
  value: string | number
  hint: string
  icon: LucideIcon
  warning?: boolean
}) {
  return (
    <Card className="gap-2 p-4 @2xl:p-5">
      <h2 className="flex items-center justify-between gap-1 text-sm font-medium">
        {label}
        <Icon
          aria-hidden="true"
          className={cn(
            "size-4 text-primary",
            warning && "text-amber-600 dark:text-amber-400",
          )}
        />
      </h2>
      <p
        className={cn(
          "text-2xl font-semibold tracking-tight [overflow-wrap:anywhere] @2xl:text-3xl",
          warning && "text-amber-700 dark:text-amber-400",
        )}
      >
        {value}
      </p>
      <p className="text-xs leading-5 text-muted-foreground">{hint}</p>
    </Card>
  )
}

function Rate({
  label,
  value,
  hint,
}: {
  label: string
  value: string | null
  hint: string
}) {
  return (
    <div className="grid grid-cols-[1fr_auto] items-center gap-x-2 gap-y-0.5">
      <dt className="text-sm">{label}</dt>
      <dd className="text-lg font-semibold">
        {value === null ? <span title="暂无可计算的样本">—</span> : `${value}%`}
      </dd>
      <dd className="col-span-2 text-xs text-muted-foreground">{hint}</dd>
    </div>
  )
}

export function Summary({ data }: { data: DashboardSummary }) {
  const { support, listing, rpa } = data
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 @3xl:grid-cols-4 @3xl:gap-4">
        <Metric
          icon={ShoppingBag}
          label="订单总数"
          value={data.order_count}
          hint="含待付款与已取消订单"
        />
        <Metric
          icon={Wallet}
          label="有效 GMV"
          value={money(data.effective_gmv)}
          hint="已付款、已发货和已完成订单"
        />
        <Metric
          icon={ChartNoAxesCombined}
          label="比价预警"
          value={data.comparison_alert_count}
          warning={data.comparison_alert_count > 0}
          hint={`竞品低价商品数 · ${providers[data.comparison_provider]}来源`}
        />
        <Metric
          icon={PackageOpen}
          label="低库存告警"
          value={data.low_stock_alert_count}
          warning={data.low_stock_alert_count > 0}
          hint="未解决告警，含已确认项"
        />
      </div>
      <div className="grid gap-4 @3xl:grid-cols-3">
        <Distribution counts={data.products_by_status} />
        <Card className="gap-3 p-4 @2xl:p-5">
          <h2 className="flex flex-wrap items-center justify-between gap-1 font-semibold">
            自动化任务
            <span className="text-xs font-normal text-muted-foreground">
              仅统计成功和失败任务
            </span>
          </h2>
          <dl className="space-y-3">
            <Rate
              label="自动上架成功率"
              value={listing.success_rate_pct}
              hint={`成功 ${listing.succeeded} · 失败 ${listing.failed}`}
            />
            <Rate
              label="RPA 成功率"
              value={rpa.success_rate_pct}
              hint={`成功 ${rpa.succeeded} · 失败 ${rpa.failed}`}
            />
          </dl>
        </Card>
        <Card className="gap-3 p-4 @2xl:p-5">
          <h2 className="flex flex-wrap items-center justify-between gap-1 font-semibold">
            AI 客服
            <span className="text-sm font-normal text-muted-foreground">
              提问量 {support.question_count} 次
            </span>
          </h2>
          <dl className="space-y-3">
            <Rate
              label="知识库命中率"
              value={support.hit_rate_pct}
              hint={`有据回答 ${support.answered_count} 次`}
            />
            <Rate
              label="转人工率"
              value={support.handoff_rate_pct}
              hint={`建议转人工 ${support.handoff_count} 次`}
            />
          </dl>
        </Card>
      </div>
    </div>
  )
}
