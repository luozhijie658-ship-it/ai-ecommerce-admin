import { useQuery } from "@tanstack/react-query"
import { Search } from "lucide-react"
import { useState } from "react"
import { type ProductPublic, ProductsService } from "@/client"
import { money } from "@/components/Automation/common"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { statuses } from "@/components/Products/products"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

const limit = 5

export function ProductDialog({
  onSelect,
  onClose,
}: {
  onSelect: (product: ProductPublic) => void
  onClose: () => void
}) {
  const [keyword, setKeyword] = useState("")
  const [q, setQuery] = useState("")
  const [page, setPage] = useState(1)
  const query = { q: q || undefined, skip: (page - 1) * limit, limit }
  const list = useQuery({
    queryKey: ["products", "list", query],
    queryFn: async ({ signal }) =>
      (await ProductsService.readProducts({ query, signal })).data,
  })

  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto">
        <DialogHeader>
          <DialogTitle>选择商品</DialogTitle>
          <DialogDescription>
            仅关联本次提问。同名商品请核对商品 ID。
          </DialogDescription>
        </DialogHeader>
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            setPage(1)
            setQuery(keyword.trim())
          }}
        >
          <Input
            aria-label="商品名称"
            maxLength={255}
            placeholder="按商品名称搜索"
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
          />
          <Button type="submit" variant="secondary">
            <Search />
            搜索
          </Button>
        </form>
        <QueryState
          query={list}
          empty={list.data?.count === 0 ? "没有匹配的商品" : undefined}
        >
          <ul className="divide-y">
            {list.data?.data.map((item) => (
              <li key={item.id}>
                <button
                  type="button"
                  onClick={() => onSelect(item)}
                  className="grid w-full cursor-pointer justify-items-start gap-1 rounded-md px-2 py-3 text-left text-sm hover:bg-accent"
                >
                  <span className="break-all font-medium">{item.name}</span>
                  <span className="break-all text-xs text-muted-foreground">
                    {statuses[item.status].label} · {item.category} ·{" "}
                    {money(item.sale_price)}
                  </span>
                  <span className="break-all text-xs text-muted-foreground">
                    商品 ID　{item.id}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {list.data && (
            <Pagination
              label="商品分页"
              page={page}
              onChange={setPage}
              count={list.data.count}
              pageSize={limit}
            />
          )}
        </QueryState>
      </DialogContent>
    </Dialog>
  )
}
