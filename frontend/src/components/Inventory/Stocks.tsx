import { useQuery } from "@tanstack/react-query"
import { Link } from "@tanstack/react-router"
import { RefreshCw, TriangleAlert } from "lucide-react"
import { useState } from "react"
import { InventoryService } from "@/client"
import { time } from "@/components/Automation/common"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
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
import useAuth from "@/hooks/useAuth"
import { cn } from "@/lib/utils"
import { type Adjustment, AdjustmentDialog } from "./AdjustmentDialog"
import { Search, type SearchProps } from "./Search"

const limit = 10

export function Stocks({ productId, onSearch }: SearchProps) {
  const admin = useAuth().user?.role === "admin"
  const [page, setPage] = useState(1)
  const [low, setLow] = useState(false)
  const [edit, setEdit] = useState<Adjustment>()
  const query = {
    product_id: productId,
    low_stock: low || undefined,
    skip: (page - 1) * limit,
    limit,
  }
  const stocks = useQuery({
    queryKey: ["inventory", "stocks", query],
    queryFn: async ({ signal }) =>
      (await InventoryService.readStocks({ query, signal })).data,
  })

  return (
    <div className="space-y-4">
      <Search
        productId={productId}
        onSearch={(ids) => {
          setPage(1)
          onSearch(ids)
        }}
        onReset={() => setLow(false)}
      >
        <Button
          type="button"
          variant={low ? "default" : "outline"}
          aria-pressed={low}
          onClick={() => {
            setPage(1)
            setLow(!low)
          }}
        >
          <TriangleAlert />
          仅看低库存
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={stocks.isFetching}
          onClick={() => stocks.refetch()}
        >
          <RefreshCw />
          刷新库存
        </Button>
      </Search>
      <QueryState
        query={stocks}
        empty={stocks.data?.count === 0 ? "暂无符合条件的商品" : undefined}
      >
        <Table aria-label="商品库存">
          <TableHeader className="max-xl:sr-only">
            <TableRow>
              <TableHead>商品 / 库存更新时间</TableHead>
              <TableHead>可售库存</TableHead>
              <TableHead>低库存阈值</TableHead>
              <TableHead>库存状态</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {stocks.data?.data.map((stock) => (
              <TableRow
                key={stock.product_id}
                className={cn(
                  "max-xl:grid max-xl:grid-cols-2 max-xl:items-center max-xl:gap-3 max-xl:p-4 max-xl:[&>td]:p-0",
                  stock.low_stock && "bg-amber-500/10 hover:bg-amber-500/15",
                )}
              >
                <TableCell className="min-w-0 whitespace-normal break-all max-xl:col-span-2 xl:max-w-64">
                  <p className="font-medium">{stock.product_name}</p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {stock.product_id}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {time(stock.stock_updated_at)}
                  </p>
                </TableCell>
                <TableCell
                  className={cn(
                    "font-semibold tabular-nums",
                    stock.low_stock && "text-amber-800 dark:text-amber-300",
                  )}
                >
                  <span className="xl:hidden">可售库存 </span>
                  {stock.available_stock}
                </TableCell>
                <TableCell className="tabular-nums max-xl:text-right">
                  <span className="xl:hidden">低库存阈值 </span>
                  {stock.low_stock_threshold}
                </TableCell>
                <TableCell className="max-xl:col-span-2">
                  {stock.low_stock ? (
                    <Badge
                      asChild
                      variant="outline"
                      className="text-amber-800 hover:underline dark:text-amber-300"
                    >
                      <Link
                        to="/inventory"
                        search={{ tab: "alerts", productId: stock.product_id }}
                      >
                        <TriangleAlert />
                        低库存 ·{" "}
                        {stock.alert?.status === "acknowledged"
                          ? "已确认"
                          : "待确认"}
                      </Link>
                    </Badge>
                  ) : (
                    <Badge variant="secondary">正常</Badge>
                  )}
                </TableCell>
                <TableCell className="max-xl:col-span-2">
                  <div className="flex flex-wrap justify-end gap-1">
                    <Button size="sm" variant="ghost" asChild>
                      <Link
                        to="/inventory"
                        search={{ tab: "logs", productId: stock.product_id }}
                      >
                        库存流水
                      </Link>
                    </Button>
                    {admin && (
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => setEdit({ stock, action: "threshold" })}
                      >
                        设置阈值
                      </Button>
                    )}
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => setEdit({ stock, action: "count" })}
                    >
                      盘点
                    </Button>
                    <Button
                      size="sm"
                      onClick={() => setEdit({ stock, action: "inbound" })}
                    >
                      入库
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Pagination
          label="库存分页"
          count={stocks.data?.count ?? 0}
          page={page}
          pageSize={limit}
          onChange={setPage}
        />
      </QueryState>
      {edit && (admin || edit.action !== "threshold") && (
        <AdjustmentDialog {...edit} onClose={() => setEdit(undefined)} />
      )}
    </div>
  )
}
