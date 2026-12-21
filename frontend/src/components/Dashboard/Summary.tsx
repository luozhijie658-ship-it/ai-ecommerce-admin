import {
  Bot,
  Boxes,
  ChartNoAxesCombined,
  Headset,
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
import { Badge } from "@/components/ui/badge"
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
  listed: "var(--chart-1)",
  approved: "var(--chart-2)",
  pending_review: "var(--chart-3)",
  rejected: "var(--chart-4)",
  delisted: "var(--chart-5)",
} satisfies Record<keyof ProductsByStatus, string>
const states = Object.keys(colors) as (keyof ProductsByStatus)[]

function Distribution({ counts }: { counts: ProductsByStatus }) {
  const total = states.reduce((sum, status) => sum + counts[status], 0)
  let offset = 0
  const segments = states.map((status) => {
    const start = offset
    const share = total ? (counts[status] / total) * 100 : 0
    offset += share
    return { status, start, share }
  })
  return (
    <Card className="order-2 min-w-0 gap-4 p-5 @container/panel">
      <h2 className="flex items-center gap-2 font-semibold">
        <Boxes className="size-4.5 text-primary" />
        商品状态分布
      </h2>
      <div className="flex flex-1 flex-col items-center justify-center gap-4 @md/panel:flex-row @md/panel:gap-10">
        <div
          aria-hidden="true"
          className="relative grid size-36 shrink-0 place-items-center"
        >
          <svg className="absolute inset-0 -rotate-90" viewBox="0 0 120 120">
            <title>商品状态占比</title>
            <circle
              cx="60"
              cy="60"
              r="51"
              fill="none"
              stroke="var(--muted)"
              strokeWidth="12"
            />
            {segments.map(
              ({ status, start, share }) =>
                share > 0 && (
                  <circle
                    key={status}
                    cx="60"
                    cy="60"
                    r="51"
                    pathLength="100"
                    fill="none"
                    stroke={colors[status]}
                    strokeWidth="12"
                    strokeDasharray={`${share === 100 ? 100 : share - Math.min(0.8, share / 4)} 100`}
                    strokeDashoffset={-start}
                  />
                ),
            )}
          </svg>
          <div className="text-center">
            <strong className="block text-2xl font-semibold tracking-tight">
              {total}
            </strong>
            <span className="text-xs text-muted-foreground">商品总数</span>
          </div>
        </div>
        <dl className="grid w-full max-w-sm gap-2 text-[13px]">
          <div className="sr-only">
            <dt>商品总数</dt>
            <dd>共 {total} 件</dd>
          </div>
          {segments.map(({ status, share }) => (
            <div key={status} className="flex items-center gap-3">
              <dt className="flex items-center gap-2 text-muted-foreground">
                <span
                  className="size-2 rounded-full"
                  style={{ background: colors[status] }}
                />
                {statuses[status].label}
              </dt>
              <dd className="ml-auto font-semibold">{counts[status]}</dd>
              <dd className="w-14 text-right text-muted-foreground">
                {total ? `${Number(share.toFixed(1))}%` : ""}
              </dd>
            </div>
          ))}
        </dl>
      </div>
    </Card>
  )
}

function Metric({
  label,
  value,
  hint,
  icon: Icon,
  tone,
  state,
}: {
  label: string
  value: string | number
  hint: string
  icon: LucideIcon
  tone: string
  state: React.ReactNode
}) {
  return (
    <Card
      className={cn(
        "metric-card @container/kpi min-w-0 gap-2 p-3.5 @xl:p-5",
        tone,
      )}
    >
      <div className="flex items-center justify-between gap-1">
        <h2 className="text-sm font-medium text-muted-foreground">{label}</h2>
        <span className="grid size-8 shrink-0 place-items-center rounded-[10px] bg-current/10 text-(--tone) @min-[155px]/kpi:size-9">
          <Icon aria-hidden="true" className="size-4.5" />
        </span>
      </div>
      <p
        className="font-semibold tracking-tight [overflow-wrap:anywhere]"
        style={{
          fontSize: `clamp(1rem, ${175 / Math.max(10, String(value).length)}cqi, 1.875rem)`,
        }}
      >
        {value}
      </p>
      <div className="mt-auto flex flex-col items-start gap-1.5 pt-1 text-xs text-muted-foreground @min-[180px]/kpi:flex-row @min-[180px]/kpi:items-center">
        {state}
        <span>{hint}</span>
      </div>
    </Card>
  )
}

function Rate({
  label,
  value,
  hint,
  color,
}: {
  label: string
  value: string | null
  hint: string
  color: string
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <dt className="text-sm text-muted-foreground">{label}</dt>
      <dd className="text-xl font-semibold">
        {value === null ? <span title="暂无可计算的样本">—</span> : `${value}%`}
      </dd>
      <dd
        className="h-1.5 overflow-hidden rounded-full bg-muted"
        aria-hidden="true"
      >
        <div
          className={cn("h-full rounded-full", color)}
          style={{ width: `${value ?? 0}%` }}
        />
      </dd>
      <dd className="text-xs leading-5 text-muted-foreground">{hint}</dd>
    </div>
  )
}

export function Summary({ data }: { data: DashboardSummary }) {
  const { support, listing, rpa } = data
  return (
    <>
      <div className="col-span-full grid grid-cols-2 gap-3 @3xl:grid-cols-4 @3xl:gap-4 @5xl:gap-5">
        <Metric
          icon={Wallet}
          label="有效 GMV"
          value={money(data.effective_gmv)}
          hint="已付款且未取消"
          tone="[--tone:var(--chart-1)]"
          state={<Badge>累计</Badge>}
        />
        <Metric
          icon={ShoppingBag}
          label="订单总数"
          value={data.order_count}
          hint="含待付款与已取消"
          tone="[--tone:var(--chart-2)]"
          state={<Badge variant="success">累计</Badge>}
        />
        <Metric
          icon={ChartNoAxesCombined}
          label="比价预警"
          value={data.comparison_alert_count}
          hint={`竞品低价 · ${providers[data.comparison_provider]}来源`}
          tone="[--tone:var(--chart-3)]"
          state={
            data.comparison_alert_count > 0 ? (
              <Badge variant="warning">需关注</Badge>
            ) : (
              <Badge variant="success">无预警</Badge>
            )
          }
        />
        <Metric
          icon={PackageOpen}
          label="低库存告警"
          value={data.low_stock_alert_count}
          hint="未解决，含已确认项"
          tone="[--tone:var(--chart-4)]"
          state={
            data.low_stock_alert_count > 0 ? (
              <Badge variant="destructive">待处理</Badge>
            ) : (
              <Badge variant="success">无告警</Badge>
            )
          }
        />
      </div>
      <Distribution counts={data.products_by_status} />
      <div className="order-3 col-span-full grid gap-4 @2xl:grid-cols-2 @5xl:gap-5">
        <Card className="gap-4 p-5">
          <h2 className="flex flex-wrap items-center gap-2 font-semibold">
            <Bot className="size-4.5 text-primary" />
            自动化任务
            <span className="ml-auto text-xs font-normal text-muted-foreground">
              仅统计成功和失败任务
            </span>
          </h2>
          <dl className="grid grid-cols-2 gap-6">
            <Rate
              label="自动上架成功率"
              value={listing.success_rate_pct}
              hint={`成功 ${listing.succeeded} · 失败 ${listing.failed}`}
              color="bg-chart-1"
            />
            <Rate
              label="RPA 成功率"
              value={rpa.success_rate_pct}
              hint={`成功 ${rpa.succeeded} · 失败 ${rpa.failed}`}
              color="bg-chart-2"
            />
          </dl>
        </Card>
        <Card className="gap-4 p-5">
          <h2 className="flex flex-wrap items-center gap-2 font-semibold">
            <Headset className="size-4.5 text-primary" />
            AI 客服
            <span className="ml-auto text-xs font-normal text-muted-foreground">
              提问量 {support.question_count} 次
            </span>
          </h2>
          <dl className="grid grid-cols-2 gap-6">
            <Rate
              label="知识库命中率"
              value={support.hit_rate_pct}
              hint={`有据回答 ${support.answered_count} 次`}
              color="bg-chart-2"
            />
            <Rate
              label="转人工率"
              value={support.handoff_rate_pct}
              hint={`建议转人工 ${support.handoff_count} 次`}
              color="bg-chart-3"
            />
          </dl>
        </Card>
      </div>
    </>
  )
}
