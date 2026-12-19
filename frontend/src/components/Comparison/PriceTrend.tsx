import { useState } from "react"
import type { HistoryEntry } from "@/client"
import {
  money,
  platforms,
  providers,
  time,
} from "@/components/Automation/common"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

function seriesName(entry: HistoryEntry) {
  return [
    platforms[entry.platform],
    entry.external_sku,
    providers[entry.provider],
  ].join(" · ")
}

export function PriceTrend({ entries }: { entries: HistoryEntry[] }) {
  const [selection, setSelection] = useState("")
  // Each provider has its own reference prices, including for the same SKU.
  const series = new Map<string, HistoryEntry[]>()
  for (const entry of entries) {
    const key = `${entry.target_id}/${entry.provider}`
    const rows = series.get(key) ?? []
    rows.unshift(entry)
    series.set(key, rows)
  }
  const key = series.has(selection) ? selection : [...series.keys()][0]
  const rows = series.get(key)
  if (!rows) return null
  const prices = rows.flatMap(({ sale_price_at_run, price }) =>
    price === null
      ? [Number(sale_price_at_run)]
      : [Number(sale_price_at_run), Number(price)],
  )
  const high = Math.max(...prices)
  const low = Math.min(...prices)
  const x = (index: number) =>
    rows.length === 1 ? "50%" : `${(100 * index) / (rows.length - 1)}%`
  const y = (price: string) =>
    high === low ? "50%" : `${(100 * (high - Number(price))) / (high - low)}%`

  return (
    <figure aria-label="价格趋势" className="space-y-3 rounded-lg border p-4">
      <figcaption className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-medium">价格趋势</span>
        <Select
          value={key}
          onValueChange={setSelection}
          disabled={series.size === 1}
        >
          <SelectTrigger
            size="sm"
            className="min-w-0 max-w-full sm:max-w-80"
            aria-label="趋势目标"
          >
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="max-w-[min(80vw,24rem)]">
            {[...series].map(([value, group]) => (
              <SelectItem key={value} value={value} className="break-all">
                {seriesName(group[0])}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </figcaption>
      {rows.some(({ price }) => price !== null) ? (
        <>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
            <span className="text-teal-700 dark:text-teal-300">● 竞品价</span>
            <span className="text-sky-700 dark:text-sky-300">┄ 我方售价</span>
            {rows.some(({ state }) => state === "anomaly") && (
              <span className="text-amber-700 dark:text-amber-300">
                ● 异常价
              </span>
            )}
            <span className="text-muted-foreground">
              按本页采集顺序 · 共 {rows.length} 次
            </span>
          </div>
          <div className="flex gap-3 py-1 text-xs tabular-nums text-muted-foreground">
            <div
              className={
                high === low ? "self-center" : "flex flex-col justify-between"
              }
            >
              <div>¥{high.toFixed(2)}</div>
              {high !== low && <div>¥{low.toFixed(2)}</div>}
            </div>
            <svg
              className="mr-1 my-1.5 h-24 min-w-0 flex-1 overflow-visible border-y border-dashed text-teal-600 dark:text-teal-300"
              role="img"
            >
              <title>
                {seriesName(rows[0])} 按采集顺序的价格趋势，失败时竞品线断开
              </title>
              {rows.map((row, index) => {
                const prev = rows[index - 1]
                return (
                  <g key={row.id}>
                    {prev && (
                      <line
                        x1={x(index - 1)}
                        x2={x(index)}
                        y1={y(prev.sale_price_at_run)}
                        y2={y(row.sale_price_at_run)}
                        className="stroke-sky-600 dark:stroke-sky-300"
                        strokeWidth="1.5"
                        strokeDasharray="4 3"
                      />
                    )}
                    <circle
                      cx={x(index)}
                      cy={y(row.sale_price_at_run)}
                      r="2.5"
                      className="fill-sky-600 dark:fill-sky-300"
                    >
                      <title>
                        {time(row.checked_at)} 我方售价{" "}
                        {money(row.sale_price_at_run)}
                      </title>
                    </circle>
                    {prev && prev.price !== null && row.price !== null && (
                      <line
                        x1={x(index - 1)}
                        x2={x(index)}
                        y1={y(prev.price)}
                        y2={y(row.price)}
                        stroke="currentColor"
                        strokeWidth="2"
                      />
                    )}
                    {row.price !== null && (
                      <circle
                        cx={x(index)}
                        cy={y(row.price)}
                        r="4"
                        stroke="var(--background)"
                        className={
                          row.state === "anomaly"
                            ? "fill-amber-500"
                            : "fill-current"
                        }
                      >
                        <title>
                          {time(row.checked_at)} 竞品价 {money(row.price)}
                        </title>
                      </circle>
                    )}
                  </g>
                )
              })}
            </svg>
          </div>
          <div className="flex justify-between gap-2 text-xs text-muted-foreground">
            <span>{time(rows[0].checked_at)}</span>
            {rows.length > 1 && (
              <span className="text-right">
                {time(rows[rows.length - 1].checked_at)}
              </span>
            )}
          </div>
        </>
      ) : (
        <p className="text-sm text-muted-foreground">
          本页该目标未取得竞品报价。
        </p>
      )}
    </figure>
  )
}
