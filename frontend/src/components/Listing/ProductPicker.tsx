import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { type ListingBatch, ProductsService } from "@/client"
import { platforms } from "@/components/Automation/common"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { ProductImage } from "@/components/Products/ProductImage"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { ListingSubmit } from "./ListingSubmit"
import { useListingSelection } from "./listing"

export function ProductPicker({
  onSubmitted,
}: {
  onSubmitted: (batch: ListingBatch) => void
}) {
  const [name, setName] = useState("")
  const [q, setQuery] = useState("")
  const [page, setPage] = useState(1)
  const [limit, setLimit] = useState(20)
  const query = {
    status: "approved",
    q: q || undefined,
    skip: (page - 1) * limit,
    limit,
  } as const
  const list = useQuery({
    queryKey: ["products", "list", query],
    queryFn: async ({ signal }) =>
      (await ProductsService.readProducts({ query, signal })).data,
  })
  const products = list.data?.data ?? []
  const { availability, chosen, canSelectAll, allChecked, selectAll, select } =
    useListingSelection(products)

  function goTo(next: number) {
    setPage(next)
    selectAll(false)
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <form
          className="flex flex-wrap gap-2"
          aria-label="搜索已通过商品"
          onSubmit={(event) => {
            event.preventDefault()
            setQuery(name.trim())
            goTo(1)
          }}
        >
          <Input
            type="search"
            aria-label="商品名称"
            className="w-48 sm:w-64"
            maxLength={255}
            placeholder="搜索已通过的商品"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <Button variant="secondary" type="submit">
            搜索
          </Button>
          <Select
            value={String(limit)}
            onValueChange={(value) => {
              setLimit(Number(value))
              goTo(1)
            }}
          >
            <SelectTrigger aria-label="每页商品数">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {[20, 50, 100].map((size) => (
                <SelectItem key={size} value={String(size)}>
                  每页 {size} 件
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </form>
        <ListingSubmit products={chosen} onSubmitted={onSubmitted} />
      </div>
      <QueryState
        query={list}
        empty={
          list.data?.count === 0
            ? q
              ? "没有匹配的商品"
              : "暂无审核通过的商品"
            : undefined
        }
      >
        <Table aria-label="已通过商品">
          <TableHeader>
            <TableRow>
              <TableHead>
                <Checkbox
                  aria-label="全选本页可上架商品"
                  disabled={!canSelectAll}
                  checked={allChecked}
                  onCheckedChange={(checked) => selectAll(checked === true)}
                />
              </TableHead>
              <TableHead>商品 / 来源</TableHead>
              <TableHead>售价</TableHead>
              <TableHead>可选目标平台</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {products.map((item) => {
              const state = availability.get(item.id)
              return (
                <TableRow key={item.id}>
                  <TableCell>
                    <Checkbox
                      aria-label={`选择${item.name}`}
                      disabled={!state?.platforms.length}
                      checked={chosen.includes(item)}
                      onCheckedChange={(checked) =>
                        select(item, checked === true)
                      }
                    />
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-3">
                      <ProductImage
                        src={item.image_url}
                        alt=""
                        className="size-10 rounded-lg border"
                      />
                      <div className="max-w-36 md:max-w-56">
                        <p className="truncate font-medium" title={item.name}>
                          {item.name}
                        </p>
                        <p className="mt-1 truncate text-xs text-muted-foreground">
                          {item.source_platform} · 版本 {item.version}
                        </p>
                      </div>
                    </div>
                  </TableCell>
                  <TableCell className="tabular-nums">
                    ¥{item.sale_price}
                  </TableCell>
                  <TableCell className="min-w-36 whitespace-normal text-muted-foreground">
                    {state
                      ? (state.reason ??
                        state.platforms.map((id) => platforms[id]).join("、"))
                      : "正在检查任务…"}
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
        <Pagination
          label="已通过商品分页"
          page={page}
          pageSize={limit}
          count={list.data?.count ?? 0}
          onChange={goTo}
        />
      </QueryState>
    </div>
  )
}
