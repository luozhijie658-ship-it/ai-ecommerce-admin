import { type ReactNode, useState } from "react"
import { z } from "zod"
import { dateRange } from "@/components/Automation/dateRange"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

interface Ids {
  productId?: string
  orderId?: string
}

export interface SearchProps extends Ids {
  onSearch: (ids: Ids) => void
}

export interface Dates {
  from?: string
  to?: string
}

export function Search({
  productId,
  orderId,
  onSearch,
  onDates,
  showOrder,
  children,
  onReset,
}: SearchProps & {
  onDates?: (dates: Dates) => void
  showOrder?: boolean
  children: ReactNode
  onReset: () => void
}) {
  const [error, setError] = useState("")
  return (
    <form
      aria-label="库存筛选"
      className="flex flex-wrap items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        const fields = new FormData(event.currentTarget)
        const field = (name: string) =>
          fields.get(name)?.toString().trim() || undefined
        const ids = { productId: field("productId"), orderId: field("orderId") }
        if (
          Object.values(ids).some((id) => id && !z.guid().safeParse(id).success)
        ) {
          setError("请输入完整的 UUID。")
          return
        }
        const start = field("from")
        const end = field("to")
        const { from, to, invalid } = dateRange(start, end)
        if (invalid) {
          setError("请检查日期范围，结束日期不能早于开始日期。")
          return
        }
        onDates?.({ from, to })
        setError("")
        onSearch(ids)
      }}
      onReset={() => {
        setError("")
        onDates?.({})
        onReset()
        onSearch({})
      }}
    >
      <Input
        key={`product-${productId}`}
        name="productId"
        type="search"
        aria-label="商品 ID"
        placeholder="商品 ID"
        defaultValue={productId}
        className="min-w-48 flex-1"
      />
      {showOrder && (
        <Input
          key={`order-${orderId}`}
          name="orderId"
          type="search"
          aria-label="订单 ID"
          placeholder="订单 ID"
          defaultValue={orderId}
          className="min-w-48 flex-1"
        />
      )}
      {onDates && (
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Input
            name="from"
            aria-label="开始日期"
            type="date"
            min="0001-01-02"
            max="9999-12-30"
            className="min-w-0 w-36"
          />
          至
          <Input
            name="to"
            aria-label="结束日期"
            type="date"
            min="0001-01-02"
            max="9999-12-30"
            className="min-w-0 w-36"
          />
        </div>
      )}
      <Button type="submit" variant="secondary">
        搜索
      </Button>
      <Button type="reset" variant="outline">
        重置
      </Button>
      {children}
      {error && (
        <p role="alert" className="w-full text-sm text-destructive">
          {error}
        </p>
      )}
    </form>
  )
}
