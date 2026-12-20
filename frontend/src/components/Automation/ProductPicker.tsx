import { useQuery } from "@tanstack/react-query"
import { Search, X } from "lucide-react"
import { useState } from "react"
import { type ProductPublic, ProductsService } from "@/client"
import { ProductImage } from "@/components/Products/ProductImage"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { money } from "./common"
import { Pagination } from "./Pagination"
import { QueryState } from "./QueryState"

interface Props {
  status: "approved" | "listed"
  selected: ProductPublic[]
  onChange: (products: ProductPublic[]) => void
  disabled?: boolean
}

export function ProductPicker({ status, selected, onChange, disabled }: Props) {
  const [name, setName] = useState("")
  const [q, setQuery] = useState("")
  const [page, setPage] = useState(1)
  const listing = status === "approved"
  const label = listing ? "已通过审核的商品" : "已上架商品"
  const limit = listing ? 10 : 5
  const query = { status, q: q || undefined, skip: (page - 1) * limit, limit }
  const list = useQuery({
    queryKey: ["products", "list", query],
    queryFn: async ({ signal }) =>
      (await ProductsService.readProducts({ query, signal })).data,
  })
  const ids = new Set(selected.map((p) => p.id))
  function remove(id: string) {
    onChange(selected.filter((product) => product.id !== id))
  }
  return (
    <div className="space-y-3">
      <form
        className="flex items-center gap-2"
        aria-label={`搜索${label}`}
        onSubmit={(event) => {
          event.preventDefault()
          setQuery(name.trim())
          setPage(1)
        }}
      >
        <Input
          type="search"
          aria-label="搜索商品名称"
          placeholder={`搜索${label}`}
          maxLength={255}
          disabled={disabled}
          className="min-w-0 sm:max-w-sm"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button type="submit" variant="secondary" disabled={disabled}>
          <Search />
          搜索
        </Button>
      </form>
      <QueryState
        query={list}
        empty={
          list.data?.count === 0
            ? q
              ? "没有匹配的商品"
              : `暂无${label}`
            : undefined
        }
      >
        <Table aria-label={label}>
          <TableHeader>
            <TableRow>
              <TableHead className="w-10">
                <span className="sr-only">选择</span>
              </TableHead>
              <TableHead>商品 / 来源</TableHead>
              <TableHead>类目</TableHead>
              <TableHead className="text-right">售价</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {list.data?.data.map((item) => (
              <TableRow
                key={item.id}
                data-state={ids.has(item.id) ? "selected" : undefined}
              >
                <TableCell>
                  <Checkbox
                    aria-label={`选择${item.name}`}
                    checked={ids.has(item.id)}
                    disabled={
                      disabled ||
                      (listing && selected.length >= 100 && !ids.has(item.id))
                    }
                    onCheckedChange={(checked) =>
                      checked ? onChange([...selected, item]) : remove(item.id)
                    }
                  />
                </TableCell>
                <TableCell>
                  <div className="flex items-center gap-3">
                    <ProductImage
                      src={item.image_url}
                      alt=""
                      className="size-9 rounded-md border"
                    />
                    <div className="max-w-36 sm:max-w-64">
                      <p className="truncate font-medium" title={item.name}>
                        {item.name}
                      </p>
                      <p className="truncate text-xs text-muted-foreground">
                        {item.source_platform} · 版本 {item.version}
                      </p>
                    </div>
                  </div>
                </TableCell>
                <TableCell className="max-w-32 truncate" title={item.category}>
                  {item.category}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {money(item.sale_price)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Pagination
          label={`${label}分页`}
          page={page}
          pageSize={limit}
          count={list.data?.count ?? 0}
          onChange={setPage}
          disabled={disabled}
        />
      </QueryState>
      {listing && !!selected.length && (
        <div className="flex max-h-36 flex-wrap gap-2 overflow-y-auto">
          {selected.map((item) => (
            <Button
              variant="outline"
              size="sm"
              key={item.id}
              aria-label={`移除${item.name}`}
              disabled={disabled}
              onClick={() => remove(item.id)}
            >
              <span className="max-w-40 truncate">{item.name}</span>
              <X />
            </Button>
          ))}
        </div>
      )}
    </div>
  )
}
