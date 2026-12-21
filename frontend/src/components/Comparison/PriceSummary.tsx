import { AlertTriangle, TrendingDown } from "lucide-react"
import type { ComparisonOverview, ComparisonSummary } from "@/client"
import { money, quoteStates } from "@/components/Automation/common"
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"

function signed(value: string | null | undefined, percent = false) {
  if (value == null) return "—"
  const sign = value.startsWith("-") ? "-" : Number(value) > 0 ? "+" : ""
  const amount = value.replace(/^-/, "")
  return sign + (percent ? `${amount}%` : money(amount))
}

export function metrics(summary: ComparisonOverview & { sale_price: string }) {
  return [
    ["我方售价", money(summary.sale_price)],
    ["竞品最低价", money(summary.min_price)],
    ["竞品最高价", money(summary.max_price)],
    ["价差", signed(summary.price_diff)],
    ["价差比例", signed(summary.price_diff_pct, true)],
  ]
}

export function Flags({ summary }: { summary: ComparisonOverview }) {
  return (
    <>
      {summary.low_price_alert && (
        <Badge variant="destructive">
          <TrendingDown className="size-3.5" />
          低价预警 ≥10%
        </Badge>
      )}
      {summary.has_anomaly && (
        <Badge variant="warning">
          <AlertTriangle className="size-3.5" />
          异常波动 ≥50%
        </Badge>
      )}
    </>
  )
}

const quoteVariants = {
  ok: "success",
  anomaly: "warning",
  failed: "destructive",
} as const

export function QuoteBadge({ state }: { state: keyof typeof quoteStates }) {
  return <Badge variant={quoteVariants[state]}>{quoteStates[state]}</Badge>
}

export function quoteStatus(summary: ComparisonSummary) {
  if (summary.run_status === "failed") return "采集失败"
  if (summary.run_status === "partial") return "部分失败"
  if (summary.min_price == null)
    return summary.quotes.length ? "无正常报价" : "暂无报价"
  return "已刷新"
}

export function PriceSummary({ summary }: { summary: ComparisonSummary }) {
  return (
    <dl className="grid grid-cols-2 gap-4 rounded-lg border bg-muted/30 p-4 tabular-nums sm:grid-cols-3 lg:grid-cols-5">
      {metrics(summary).map(([label, value], index) => (
        <div
          key={label}
          className={cn("min-w-0", index === 0 && "max-sm:col-span-2")}
        >
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd
            className={cn(
              "mt-1 break-all font-semibold",
              index >= 3 &&
                summary.low_price_alert &&
                "text-rose-700 dark:text-rose-300",
            )}
          >
            {value}
          </dd>
        </div>
      ))}
    </dl>
  )
}
