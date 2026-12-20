import { useMutation, useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { InventoryService, type StockPublic } from "@/client"
import { showError } from "@/components/Automation/common"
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
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"

const actions = {
  inbound: { title: "入库", label: "入库数量", hint: "按到货数量增加库存。" },
  count: {
    title: "盘点",
    label: "实盘数量",
    hint: "实盘数量将替换当前可售库存，请填写清点后的总数。",
  },
  threshold: {
    title: "设置阈值",
    label: "低库存阈值",
    hint: "设为 0 可关闭此商品的低库存告警。",
  },
}

export interface Adjustment {
  action: keyof typeof actions
  stock: StockPublic
}

export function AdjustmentDialog({
  stock,
  action,
  onClose,
}: Adjustment & { onClose: () => void }) {
  const client = useQueryClient()
  const request = useIdempotencyKey()
  const { title, label, hint } = actions[action]
  const setting = action === "threshold"
  const mutation = useMutation({
    mutationFn: async (fields: FormData) => {
      const path = { product_id: stock.product_id }
      const quantity = Number(fields.get("quantity"))
      if (action === "threshold") {
        const { data } = await InventoryService.setThreshold({
          path,
          body: { threshold: quantity },
        })
        return data
      }
      const note = fields.get("note")?.toString().trim() || undefined
      const headers = {
        "Idempotency-Key": request.keyFor({ path, action, quantity, note }),
      }
      const { data } =
        action === "inbound"
          ? await InventoryService.inbound({
              path,
              headers,
              body: { quantity, note },
            })
          : await InventoryService.countStock({
              path,
              headers,
              body: { counted_stock: quantity, note },
            })
      return data
    },
    onSuccess: (data) => {
      request.reset()
      toast.success(
        setting
          ? `低库存阈值已设为 ${data.low_stock_threshold}`
          : `${title}完成，可售库存 ${data.available_stock}`,
      )
      onClose()
    },
    onError: showError,
    onSettled: () => client.invalidateQueries({ queryKey: ["inventory"] }),
  })

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && !mutation.isPending && onClose()}
    >
      <DialogContent showCloseButton={!mutation.isPending}>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription className="break-all">
            {stock.product_name} · 当前可售 {stock.available_stock} 件
          </DialogDescription>
        </DialogHeader>
        <form
          className="space-y-5"
          onSubmit={(event) => {
            event.preventDefault()
            if (!mutation.isPending)
              mutation.mutate(new FormData(event.currentTarget))
          }}
        >
          <div className="space-y-2">
            <Label htmlFor="adjustment-value">{label}</Label>
            <Input
              id="adjustment-value"
              type="number"
              name="quantity"
              required
              min={action === "inbound" ? 1 : 0}
              max={2147483647}
              step={1}
              defaultValue={setting ? stock.low_stock_threshold : undefined}
              disabled={mutation.isPending}
              aria-describedby="adjustment-hint"
            />
            <p id="adjustment-hint" className="text-sm text-muted-foreground">
              {hint}
            </p>
          </div>
          {!setting && (
            <div className="space-y-2">
              <Label htmlFor="adjustment-note">备注</Label>
              <Input
                id="adjustment-note"
                name="note"
                placeholder="选填，最多 500 字"
                maxLength={500}
                disabled={mutation.isPending}
              />
            </div>
          )}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={mutation.isPending}
              onClick={onClose}
            >
              取消
            </Button>
            <LoadingButton type="submit" loading={mutation.isPending}>
              {setting ? "保存阈值" : `确认${title}`}
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
