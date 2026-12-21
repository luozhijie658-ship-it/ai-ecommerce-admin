import { useQuery } from "@tanstack/react-query"
import { ChartNoAxesCombined } from "lucide-react"
import { useId, useState } from "react"
import { DashboardService, type Days, type OrderPoint } from "@/client"
import { money } from "@/components/Automation/common"
import { QueryState } from "@/components/Automation/QueryState"
import { Button } from "@/components/ui/button"
import { Card } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { UpdatedAt } from "./Summary"

const tick = new Intl.NumberFormat("zh-CN", {
  notation: "compact",
  maximumFractionDigits: 2,
})
const intervals = 4

// Keep tick spacing readable, with whole orders on the right axis.
function axisStep(values: number[], minimum: number) {
  const peak = Math.max(...values)
  if (!peak) return 1
  const step = Math.max(peak / intervals, minimum)
  const unit = 10 ** Math.floor(Math.log10(step))
  const factor = [1, 2, 3, 5, 10].find((n) => n * unit >= step) ?? 10
  return factor * unit
}

function Axis({ step }: { step: number }) {
  return (
    <div
      aria-hidden="true"
      className="flex h-full flex-col justify-between text-[11px] leading-none text-muted-foreground"
    >
      {Array.from({ length: intervals + 1 }, (_, index) => (
        <span key={index} className="leading-0">
          {tick.format(step * (intervals - index))}
        </span>
      ))}
    </div>
  )
}

function tickClass(index: number, count: number) {
  if (count === 7 && (index === 0 || index === count - 1)) return ""
  if (index === 0) return "left-0"
  if (index === count - 1) return "right-0"
  if (index === Math.floor((count - 1) / 2)) return ""
  return count === 7 || index === 7 || index === 21
    ? "hidden @xl:block"
    : "hidden"
}

function Chart({ points }: { points: OrderPoint[] }) {
  const id = useId()
  const [date, setDate] = useState<string>()
  const [open, setOpen] = useState(false)
  const active = points.findIndex((point) => point.date === date)
  const selected = active < 0 ? points.length - 1 : active
  const day = points[selected]
  const counts = points.map((point) => point.order_count)
  const gmv = points.map((point) => Number(point.effective_gmv))
  const orderStep = axisStep(counts, 1)
  const gmvStep = axisStep(gmv, 0.01)
  const width = 100 / points.length
  const x = (i: number) => (i + 0.5) * width
  const y = (i: number) => 100 - (gmv[i] / (intervals * gmvStep)) * 100
  const barWidth = Math.min(4, width * 0.45)

  // Horizontal tangents keep each segment within the two actual daily values.
  const line = points
    .map((_, i) => {
      if (!i) return `M ${x(0)} ${y(0)}`
      const mid = i * width
      return `C ${mid} ${y(i - 1)} ${mid} ${y(i)} ${x(i)} ${y(i)}`
    })
    .join(" ")
  function show(value: string) {
    setDate(value)
    setOpen(true)
  }

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-muted-foreground">
        <span className="flex items-center gap-2">
          <span className="h-[3px] w-4 rounded-full bg-chart-1" />
          有效 GMV（元）
        </span>
        <span className="flex items-center gap-2">
          <span className="size-2.5 rounded-[3px] bg-chart-2" />
          订单量（单）
        </span>
      </div>
      <div className="mt-2 mb-6 grid min-h-44 flex-1 grid-cols-[auto_minmax(0,1fr)_auto] gap-2 @xl:gap-3">
        <Axis step={gmvStep} />
        <div className="relative">
          <svg
            className="absolute inset-0 size-full overflow-visible"
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
          >
            <title>每日有效销售额与订单量</title>
            <defs>
              <linearGradient id={`${id}-area`} x1="0" y1="0" x2="0" y2="1">
                <stop stopColor="var(--chart-1)" stopOpacity=".3" />
                <stop offset="1" stopColor="var(--chart-1)" stopOpacity=".02" />
              </linearGradient>
              <linearGradient id={`${id}-bar`} x1="0" y1="0" x2="0" y2="1">
                <stop stopColor="var(--chart-2)" stopOpacity=".85" />
                <stop offset="1" stopColor="var(--chart-2)" stopOpacity=".24" />
              </linearGradient>
            </defs>
            {Array.from({ length: intervals + 1 }, (_, i) => (
              <line
                key={i}
                x1="0"
                x2="100"
                y1={(i * 100) / intervals}
                y2={(i * 100) / intervals}
                stroke="var(--border)"
                strokeDasharray={i === intervals ? undefined : "3 5"}
                vectorEffect="non-scaling-stroke"
              />
            ))}
            <path
              d={`${line} L ${x(points.length - 1)} 100 L ${x(0)} 100 Z`}
              fill={`url(#${id}-area)`}
            />
            {points.map((point, i) => {
              const height = (point.order_count / (orderStep * intervals)) * 100
              return (
                <rect
                  key={point.date}
                  x={x(i) - barWidth / 2}
                  y={100 - height}
                  width={barWidth}
                  height={height}
                  rx={Math.min(barWidth / 2, 0.7)}
                  ry="1.6"
                  fill={`url(#${id}-bar)`}
                />
              )
            })}
            <path
              d={line}
              fill="none"
              stroke="var(--chart-1)"
              strokeWidth="2.5"
              strokeLinecap="round"
              vectorEffect="non-scaling-stroke"
            />
          </svg>
          {!counts.some(Boolean) && !open && (
            <div className="absolute inset-0 grid place-items-center text-xs text-muted-foreground">
              本期暂无订单
            </div>
          )}
          <fieldset
            className="absolute inset-0 flex min-w-0"
            onMouseLeave={() => setOpen(false)}
            onBlur={() => setOpen(false)}
            onKeyDown={(event) => {
              if (event.key === "Escape") setOpen(false)
            }}
          >
            <legend className="sr-only">选择下单日期（UTC）</legend>
            {points.map((point, i) => (
              <label
                key={point.date}
                onMouseEnter={() => show(point.date)}
                className="relative flex min-w-0 flex-1 cursor-crosshair justify-center rounded-sm has-focus-visible:ring-2 has-focus-visible:ring-ring"
              >
                <input
                  type="radio"
                  name="trend-day"
                  className="sr-only"
                  aria-label={`${point.date}，订单量 ${point.order_count} 单，有效销售额 ${money(point.effective_gmv)}`}
                  checked={i === selected}
                  onFocus={() => show(point.date)}
                  onClick={() => show(point.date)}
                  onChange={() => show(point.date)}
                />
                {open && i === selected && (
                  <span className="h-full border-l border-dashed border-chart-1/70" />
                )}
                {(points.length === 7 || (open && i === selected)) && (
                  <span
                    aria-hidden="true"
                    style={{ top: `${y(i)}%` }}
                    className={cn(
                      "absolute size-2 -translate-y-1/2 rounded-full border-2 border-chart-1 bg-card",
                      open &&
                        i === selected &&
                        "size-3 bg-chart-1 ring-4 ring-chart-1/25",
                    )}
                  />
                )}
                <span
                  className={cn(
                    "absolute top-full mt-2 whitespace-nowrap text-[11px] text-muted-foreground",
                    open && i === selected && "font-semibold text-foreground",
                    tickClass(i, points.length),
                  )}
                >
                  {point.date.slice(5).replace("-", "/")}
                </span>
              </label>
            ))}
          </fieldset>
          {open && (
            <div
              role="tooltip"
              className="pointer-events-none absolute top-2 z-10 w-44 max-w-full space-y-2 rounded-lg border bg-popover/95 p-3 text-xs text-popover-foreground shadow-xl backdrop-blur-md"
              style={
                x(selected) < 50
                  ? {
                      left: `min(calc(${x(selected)}% + 12px), max(0px, 100% - 11rem))`,
                    }
                  : {
                      right: `min(calc(${100 - x(selected)}% + 12px), max(0px, 100% - 11rem))`,
                    }
              }
            >
              <time dateTime={day.date} className="block text-muted-foreground">
                {day.date}
              </time>
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="size-2 rounded-full bg-chart-1" />
                有效 GMV
                <strong className="ml-auto break-all">
                  {money(day.effective_gmv)}
                </strong>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="size-2 rounded-full bg-chart-2" />
                订单量
                <strong className="ml-auto">{day.order_count} 单</strong>
              </div>
            </div>
          )}
        </div>
        <Axis step={orderStep} />
      </div>
      <p className="text-xs leading-5 text-muted-foreground">
        按下单日统计，已取消订单计入订单量，扣除销售额。
      </p>
    </>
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
    <section aria-label="订单趋势" className="order-1 min-w-0 @4xl:col-span-2">
      <Card className="h-full gap-4 p-4 @xl:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 font-semibold">
              <ChartNoAxesCombined className="size-4.5 text-primary" />
              订单趋势
            </h2>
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
                className="h-7 px-2.5 text-xs text-muted-foreground aria-pressed:bg-card aria-pressed:text-primary aria-pressed:shadow-sm"
              >
                近 {range} 天
              </Button>
            ))}
          </div>
        </div>
        <QueryState
          query={trend}
          loading={
            <Skeleton
              role="status"
              aria-label="正在加载订单趋势"
              className="h-56"
            />
          }
          empty={trend.data?.data.length === 0 ? "本期暂无趋势数据" : undefined}
        >
          {trend.isSuccess && <Chart key={days} points={trend.data.data} />}
        </QueryState>
      </Card>
    </section>
  )
}
