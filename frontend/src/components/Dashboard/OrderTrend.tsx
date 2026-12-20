import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { DashboardService, type Days, type OrderPoint } from "@/client"
import { money } from "@/components/Automation/common"
import { QueryState } from "@/components/Automation/QueryState"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { cn } from "@/lib/utils"
import { UpdatedAt } from "./Summary"

const tick = new Intl.NumberFormat("zh-CN", {
  notation: "compact",
  maximumFractionDigits: 2,
})

function Plot({ values, line = false }: { values: number[]; line?: boolean }) {
  const peak = Math.max(...values)
  const y = (value: number) => (peak === 0 ? 100 : 100 - (value / peak) * 100)
  const step = 100 / values.length
  const path = values.map((v, i) => `${(i + 0.5) * step},${y(v)}`).join(" ")
  return (
    <>
      <div className="flex flex-col justify-between text-right text-xs text-muted-foreground">
        <span className="-translate-y-1/2">
          {peak > 0 && tick.format(peak)}
        </span>
        <span>{line ? "元" : "单"}</span>
        <span className="translate-y-1/2">0</span>
      </div>
      <svg
        className={cn(
          "h-20 w-full overflow-visible border-y",
          line ? "text-primary" : "text-sky-600 dark:text-sky-400",
        )}
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
      >
        <title>{line ? "有效销售额（元）" : "订单量（单）"}</title>
        <line
          x1="0"
          x2="100"
          y1="50"
          y2="50"
          stroke="var(--border)"
          vectorEffect="non-scaling-stroke"
          strokeDasharray="4 4"
        />
        {line ? (
          <>
            <polygon
              points={`${step / 2},100 ${path} ${100 - step / 2},100`}
              fill="currentColor"
              opacity=".1"
            />
            <polyline
              points={path}
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
              vectorEffect="non-scaling-stroke"
              strokeLinejoin="round"
            />
          </>
        ) : (
          values.map((value, i) => (
            <rect
              key={i}
              x={(i + 0.2) * step}
              width={step * 0.6}
              y={y(value)}
              height={100 - y(value)}
              fill="currentColor"
              opacity=".8"
            />
          ))
        )}
      </svg>
    </>
  )
}

function tickClass(index: number, count: number) {
  if (index === 0) return "left-0"
  if (index === count - 1) return "right-0"
  if (index === Math.floor((count - 1) / 2)) return ""
  return count === 7 || index === 7 || index === 21
    ? "hidden @xl:block"
    : "hidden"
}

function Chart({ points }: { points: OrderPoint[] }) {
  const [date, setDate] = useState<string>()
  const selected =
    points.find((point) => point.date === date) ?? points[points.length - 1]
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
        <time dateTime={selected.date} className="font-medium">
          {selected.date}
        </time>
        <span className="flex items-center gap-2">
          <span className="size-2.5 rounded-sm bg-sky-600 dark:bg-sky-400" />
          订单量 <strong>{selected.order_count} 单</strong>
        </span>
        <span className="flex items-center gap-2">
          <span className="h-0.5 w-4 bg-primary" />
          有效销售额 <strong>{money(selected.effective_gmv)}</strong>
        </span>
      </div>
      <div className="relative grid grid-cols-[auto_1fr] gap-x-3 gap-y-6 pr-1">
        <Plot values={points.map((point) => point.order_count)} />
        <Plot
          line
          values={points.map((point) => Number(point.effective_gmv))}
        />
        <fieldset className="absolute inset-0 col-start-2 row-start-1 row-end-3 flex min-w-0">
          <legend className="sr-only">选择下单日期（UTC）</legend>
          {points.map((point, i) => (
            <label
              key={point.date}
              onMouseEnter={() => setDate(point.date)}
              className="relative flex flex-1 cursor-crosshair justify-center has-focus-visible:ring-2 has-focus-visible:ring-ring"
            >
              <input
                type="radio"
                name="trend-day"
                className="peer sr-only"
                aria-label={`${point.date}，订单量 ${point.order_count} 单，有效销售额 ${money(point.effective_gmv)}`}
                checked={point === selected}
                onChange={() => setDate(point.date)}
              />
              <span className="h-full border-l border-dashed border-transparent peer-checked:border-foreground/50" />
              <span
                className={cn(
                  "absolute top-full mt-2 whitespace-nowrap text-xs text-muted-foreground peer-checked:font-semibold peer-checked:text-foreground",
                  tickClass(i, points.length),
                )}
              >
                {point.date.slice(5).replace("-", "/")}
              </span>
            </label>
          ))}
        </fieldset>
      </div>
      <p className="pt-3 text-xs text-muted-foreground">
        按下单日统计，已取消订单保留订单量并扣除销售额。选择日期查看当日数值。
      </p>
    </div>
  )
}

export function OrderTrend() {
  const [days, setDays] = useState<Days>(7)
  const trend = useQuery({
    queryKey: ["dashboard", "order-trend", days],
    queryFn: async ({ signal }) =>
      (await DashboardService.readOrderTrend({ query: { days }, signal })).data,
    retry: false,
  })
  return (
    <section aria-label="订单趋势">
      <Card className="gap-4 p-4 @2xl:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold">订单趋势</h2>
            {trend.isSuccess && (
              <p className="mt-1 text-xs text-muted-foreground">
                <UpdatedAt value={trend.data.as_of} />
              </p>
            )}
          </div>
          <div className="flex gap-1 rounded-lg bg-muted p-1">
            {([7, 30] as const).map((range) => (
              <Button
                key={range}
                size="sm"
                variant="ghost"
                aria-pressed={days === range}
                onClick={() => setDays(range)}
                className="aria-pressed:bg-background aria-pressed:shadow-sm"
              >
                近 {range} 天
              </Button>
            ))}
          </div>
        </div>
        <QueryState query={trend}>
          {trend.isSuccess && <Chart key={days} points={trend.data.data} />}
        </QueryState>
      </Card>
    </section>
  )
}
