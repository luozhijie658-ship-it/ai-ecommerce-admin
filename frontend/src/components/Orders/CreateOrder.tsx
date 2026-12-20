import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { X } from "lucide-react"
import { useState } from "react"
import {
  InventoryService,
  type OrderCreate,
  OrdersService,
  type ProductPublic,
} from "@/client"
import { automationError, money } from "@/components/Automation/common"
import { ProductPicker } from "@/components/Automation/ProductPicker"
import { useIdempotencyKey } from "@/components/Automation/useIdempotencyKey"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { sources } from "./OrderDetails"

function Line({
  product,
  onRemove,
}: {
  product: ProductPublic
  onRemove: () => void
}) {
  const [value, setValue] = useState("1")
  const stock = useQuery({
    queryKey: ["inventory", "stock", product.id],
    queryFn: async ({ signal }) =>
      (
        await InventoryService.readStock({
          path: { product_id: product.id },
          signal,
        })
      ).data,
  })
  const available = stock.data?.available_stock
  return (
    <li className="flex items-center gap-2 py-2">
      <div className="min-w-0 flex-1 space-y-1">
        <p className="break-all font-medium">{product.name}</p>
        <p className="text-xs text-muted-foreground">
          {money(product.sale_price)} · 可售库存{" "}
          {available ?? (stock.isError ? "未知" : "查询中…")}
          {available != null && Number(value) > available && (
            <span className="ml-2 text-destructive">库存不足</span>
          )}
        </p>
      </div>
      <Input
        className="w-24"
        aria-label={`${product.name}数量`}
        name={product.id}
        type="number"
        required
        min={1}
        max={2147483647}
        step={1}
        value={value}
        onChange={(e) => setValue(e.target.value)}
      />
      <Button
        type="button"
        variant="ghost"
        size="icon-sm"
        aria-label={`移除${product.name}`}
        onClick={onRemove}
      >
        <X />
      </Button>
    </li>
  )
}

export function CreateOrder({
  onCreated,
  onClose,
}: {
  onCreated: (id: string) => void
  onClose: () => void
}) {
  const [selected, setSelected] = useState<ProductPublic[]>([])
  const [source, setSource] = useState<OrderCreate["source"]>("manual")
  const [external, setExternal] = useState("")
  const client = useQueryClient()
  const { keyFor, reset } = useIdempotencyKey()
  const create = useMutation({
    mutationFn: (body: OrderCreate) =>
      OrdersService.createOrder({
        body,
        headers: { "Idempotency-Key": keyFor(body) },
      }),
    onSuccess: ({ data }) => {
      reset()
      client.invalidateQueries({ queryKey: ["orders"] })
      client.invalidateQueries({ queryKey: ["inventory"] })
      onCreated(data.id)
    },
    onError: (error) => {
      if (
        isAxiosError(error) &&
        [404, 409].includes(error.response?.status ?? 0)
      ) {
        client.invalidateQueries({ queryKey: ["products"] })
        client.invalidateQueries({ queryKey: ["inventory"] })
      }
    },
  })

  function select(products: ProductPublic[]) {
    setSelected(products)
    create.reset()
  }
  const pending = create.isPending
  const sync = source === "external_sync"
  return (
    <Dialog open onOpenChange={(open) => !open && !pending && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto text-sm sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>创建订单</DialogTitle>
          <DialogDescription>
            仅可选择已上架商品，提交时按最新售价结算。任一商品库存不足时，整单不创建，也不扣减库存。
          </DialogDescription>
        </DialogHeader>
        <ProductPicker
          status="listed"
          selected={selected}
          onChange={select}
          disabled={pending}
        />
        <form
          aria-label="订单信息"
          className="space-y-4"
          onChange={() => create.isError && create.reset()}
          onSubmit={(event) => {
            event.preventDefault()
            if (!selected.length || pending || (sync && !external.trim()))
              return
            const fields = new FormData(event.currentTarget)
            create.mutate({
              source,
              ...(sync && { external_order_id: external.trim() }),
              items: selected.map(({ id }) => ({
                product_id: id,
                quantity: Number(fields.get(id)),
              })),
            })
          }}
        >
          <fieldset disabled={pending} className="space-y-3">
            <div className="flex flex-wrap gap-2">
              <Select
                disabled={pending}
                value={source}
                onValueChange={(value) => {
                  setSource(value as OrderCreate["source"])
                  create.reset()
                }}
              >
                <SelectTrigger aria-label="订单来源">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(sources).map(([value, label]) => (
                    <SelectItem key={value} value={value}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {sync && (
                <Input
                  aria-label="外部订单号"
                  placeholder="外部订单号"
                  className="min-w-40 flex-1"
                  required
                  maxLength={128}
                  value={external}
                  onChange={(e) => setExternal(e.target.value)}
                />
              )}
            </div>
            {selected.length > 0 && (
              <>
                <h3 className="font-medium">
                  订单明细（{selected.length} 种商品）
                </h3>
                <ul className="divide-y border-y">
                  {selected.map((product) => (
                    <Line
                      key={product.id}
                      product={product}
                      onRemove={() =>
                        select(selected.filter((p) => p.id !== product.id))
                      }
                    />
                  ))}
                </ul>
              </>
            )}
          </fieldset>
          {create.isError && (
            <p role="alert" className="text-destructive">
              {automationError(create.error)}
            </p>
          )}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={onClose}
              disabled={pending}
            >
              取消
            </Button>
            <LoadingButton
              type="submit"
              loading={pending}
              disabled={!selected.length || (sync && !external.trim())}
            >
              提交订单
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
