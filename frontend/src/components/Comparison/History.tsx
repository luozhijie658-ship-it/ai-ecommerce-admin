import { useQuery } from "@tanstack/react-query"
import { useState } from "react"

import { ComparisonService, type HistoryEntry } from "@/client"
import {
  money,
  platforms,
  providers,
  quoteStates,
  time,
} from "@/components/Automation/common"
import { FilterSelect } from "@/components/Automation/FilterSelect"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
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
import { PriceTrend } from "./PriceTrend"

type Filters = Partial<
  Pick<HistoryEntry, "platform" | "provider" | "state" | "run_id">
> & {
  target?: HistoryEntry
  start?: string
  end?: string
}

const pageSize = 20

// The API's upper bound is exclusive. Include the entire selected local day.
function dayStart(day?: string, nextDay = false) {
  if (day?.length !== 10) return undefined
  const date = new Date(`${day}T00:00:00`)
  if (nextDay) date.setDate(date.getDate() + 1)
  return date.toJSON() ?? undefined
}

export function History({ productId }: { productId: string }) {
  const [page, setPage] = useState(1)
  const [filters, setFilters] = useState<Filters>({})
  const { platform, provider, state, target, run_id, start, end } = filters
  const from = dayStart(start)
  const to = dayStart(end, true)
  const invalid =
    (start && !from) || (end && !to) || (start && end && start > end)
  const query = {
    skip: (page - 1) * pageSize,
    limit: pageSize,
    platform,
    provider,
    state,
    run_id,
    target_id: target?.target_id,
    from,
    to,
  }
  const history = useQuery({
    queryKey: ["comparison", productId, "history", query],
    queryFn: async ({ signal }) =>
      (
        await ComparisonService.readPriceHistory({
          path: { product_id: productId },
          query,
          signal,
        })
      ).data,
    enabled: !invalid,
  })
  function apply(values: Filters) {
    setFilters(values)
    setPage(1)
  }
  const empty = Object.values(filters).some(Boolean)
    ? "没有匹配的记录"
    : "暂无价格记录"
  return (
    <div className="min-w-0 space-y-4">
      <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap">
        <FilterSelect
          label="历史平台"
          all="全部平台"
          options={platforms}
          value={platform}
          onChange={(value) =>
            apply({ ...filters, platform: value, target: undefined })
          }
          className="max-sm:w-full"
        />
        <FilterSelect
          label="历史来源"
          all="全部来源"
          options={providers}
          value={provider}
          onChange={(value) => apply({ ...filters, provider: value })}
          className="max-sm:w-full"
        />
        <FilterSelect
          label="报价结果"
          all="全部结果"
          options={quoteStates}
          value={state}
          onChange={(value) => apply({ ...filters, state: value })}
          className="max-sm:w-full"
        />
        <Button variant="outline" onClick={() => apply({})}>
          重置
        </Button>
        <div className="col-span-2 flex min-w-0 flex-wrap items-center gap-2 sm:ml-auto">
          <Input
            type="date"
            className="w-auto flex-1"
            aria-label="开始日期"
            value={start ?? ""}
            max={end || "9999-12-31"}
            onChange={(event) =>
              apply({ ...filters, start: event.target.value })
            }
          />
          <span className="text-sm text-muted-foreground">至</span>
          <Input
            type="date"
            className="w-auto flex-1"
            aria-label="结束日期"
            value={end ?? ""}
            min={start}
            max="9999-12-30"
            onChange={(event) => apply({ ...filters, end: event.target.value })}
          />
        </div>
      </div>
      {(target || run_id) && (
        <div className="flex flex-wrap gap-2">
          {target && (
            <Button
              size="sm"
              variant="secondary"
              className="max-w-full"
              onClick={() => apply({ ...filters, target: undefined })}
            >
              <span className="truncate">
                {platforms[target.platform]} · {target.external_sku}
              </span>{" "}
              ×
            </Button>
          )}
          {run_id && (
            <Button
              size="sm"
              variant="secondary"
              title={run_id}
              onClick={() => apply({ ...filters, run_id: undefined })}
            >
              批次 {run_id.slice(0, 8)} ×
            </Button>
          )}
        </div>
      )}
      {invalid ? (
        <p role="alert" className="text-sm text-destructive">
          请检查日期格式，结束日期不能早于开始日期。
        </p>
      ) : (
        <QueryState
          query={history}
          empty={history.data?.count === 0 ? empty : undefined}
        >
          <PriceTrend entries={history.data?.data ?? []} />
          <Table aria-label="价格历史记录">
            <TableHeader>
              <TableRow>
                <TableHead>采集时间 / 批次</TableHead>
                <TableHead>平台 / SKU</TableHead>
                <TableHead>来源</TableHead>
                <TableHead className="text-right">当时我方售价</TableHead>
                <TableHead className="text-right">竞品价</TableHead>
                <TableHead className="text-right">参考价</TableHead>
                <TableHead>结果</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {history.data?.data.map((entry) => (
                <TableRow key={entry.id} className="tabular-nums">
                  <TableCell>
                    <time dateTime={entry.checked_at} className="block text-xs">
                      {time(entry.checked_at)}
                    </time>
                    <button
                      type="button"
                      className="text-xs text-primary hover:underline"
                      title={entry.run_id}
                      onClick={() =>
                        apply({ ...filters, run_id: entry.run_id })
                      }
                    >
                      仅看本批次
                    </button>
                  </TableCell>
                  <TableCell>
                    {platforms[entry.platform]}
                    <button
                      type="button"
                      className="block max-w-36 whitespace-normal break-all text-left text-xs text-primary hover:underline"
                      title="仅看此目标"
                      onClick={() => apply({ ...filters, target: entry })}
                    >
                      {entry.external_sku}
                    </button>
                  </TableCell>
                  <TableCell>{providers[entry.provider]}</TableCell>
                  <TableCell className="text-right">
                    {money(entry.sale_price_at_run)}
                  </TableCell>
                  <TableCell className="text-right font-medium">
                    {money(entry.price)}
                  </TableCell>
                  <TableCell className="text-right">
                    {money(entry.reference_price)}
                  </TableCell>
                  <TableCell
                    className={
                      entry.state === "anomaly"
                        ? "text-amber-700 dark:text-amber-300"
                        : entry.state === "failed"
                          ? "text-destructive"
                          : undefined
                    }
                  >
                    {quoteStates[entry.state]}
                    {entry.error && (
                      <p className="min-w-24 max-w-48 whitespace-normal break-all text-xs">
                        {entry.error}
                      </p>
                    )}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Pagination
            label="价格历史分页"
            page={page}
            pageSize={pageSize}
            count={history.data?.count ?? 0}
            onChange={setPage}
          />
        </QueryState>
      )}
    </div>
  )
}
