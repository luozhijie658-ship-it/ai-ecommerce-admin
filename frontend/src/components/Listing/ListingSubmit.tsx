import { useMutation, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { Upload } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import {
  type ListingBatch,
  type ListingCreate,
  ListingService,
  type ProductPublic,
} from "@/client"
import {
  automationError,
  platforms,
  providers,
} from "@/components/Automation/common"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  type Platform,
  platformIds,
  refreshListing,
  useListingAvailability,
} from "./listing"

interface Props {
  products: ProductPublic[]
  onSubmitted: (batch: ListingBatch) => void
}

function uncertain(error: unknown) {
  return (
    isAxiosError(error) && (!error.response || error.response.status >= 500)
  )
}

export function ListingSubmit({ products, onSubmitted }: Props) {
  const client = useQueryClient()
  const [selection, setSelection] = useState<ProductPublic[]>([])
  const [platform, setPlatform] = useState<Platform>()
  const availability = useListingAvailability(selection)
  const ready = selection.every((item) => availability.has(item.id))
  const allowed = platformIds.filter((id) =>
    selection.every((item) =>
      availability.get(item.id)?.platforms.includes(id),
    ),
  )
  const submit = useMutation({
    mutationFn: ({ key, body }: { key: string; body: ListingCreate }) =>
      ListingService.createTasks({ headers: { "Idempotency-Key": key }, body }),
    onSuccess: ({ data }) => {
      toast.success(
        `${providers[data.provider]}上架已受理，共 ${data.tasks.length} 件商品`,
      )
      setSelection([])
      refreshListing(client)
      onSubmitted(data)
    },
    onError: (error) => {
      if (!uncertain(error)) refreshListing(client)
    },
  })
  // The server might have committed despite a lost response. Even if the
  // products have since left this page, the original request is safe to replay.
  const replay = uncertain(submit.error)
  const pending = submit.isPending
  const changed = selection.some(
    (item) =>
      !products.some((p) => p.id === item.id && p.version === item.version),
  )
  function close() {
    if (pending) return
    if (replay) refreshListing(client)
    setSelection([])
  }

  return (
    <>
      <Button
        disabled={!products.length || products.length > 100 || pending}
        onClick={() => {
          submit.reset()
          setPlatform(undefined)
          setSelection(products)
        }}
      >
        <Upload />
        自动上架{products.length ? `（${products.length}）` : ""}
      </Button>
      <Dialog
        open={selection.length > 0}
        onOpenChange={(open) => !open && close()}
      >
        <DialogContent
          showCloseButton={!pending}
          className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto"
        >
          <DialogHeader>
            <DialogTitle>发起自动上架</DialogTitle>
            <DialogDescription>
              已选 {selection.length} 件商品。整批提交后，每件商品独立执行。
            </DialogDescription>
          </DialogHeader>
          <ul className="max-h-48 divide-y overflow-y-auto rounded-md border text-sm">
            {selection.map((item) => (
              <li
                key={item.id}
                className="flex justify-between gap-3 px-3 py-2"
              >
                <span className="break-all">{item.name}</span>
                <span className="tabular-nums">¥{item.sale_price}</span>
              </li>
            ))}
          </ul>
          <Select
            value={platform ?? ""}
            disabled={!ready || pending || replay || changed}
            onValueChange={(value) => setPlatform(value as Platform)}
          >
            <SelectTrigger aria-label="目标平台" className="w-full">
              <SelectValue placeholder="选择目标平台" />
            </SelectTrigger>
            <SelectContent>
              {platformIds.map((id) => (
                <SelectItem
                  key={id}
                  value={id}
                  disabled={!allowed.includes(id)}
                >
                  {platforms[id]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          {submit.isError ? (
            <p role="alert" className="text-sm text-destructive">
              {replay
                ? "暂时无法确认提交结果。重新发送将沿用原请求，不会重复上架。"
                : automationError(submit.error)}
            </p>
          ) : !pending && ready && (changed || !allowed.length) ? (
            <p role="alert" className="text-sm text-destructive">
              {changed
                ? "所选商品已变化，请重新选择。"
                : "没有共同可用的目标平台，请分批选择或重试原任务。"}
            </p>
          ) : (
            <p className="text-sm text-muted-foreground">
              同一审批版本已提交的平台不可重复选择。模拟任务不会发布到真实平台。
            </p>
          )}
          <DialogFooter>
            <Button variant="outline" onClick={close} disabled={pending}>
              取消
            </Button>
            <LoadingButton
              loading={pending}
              disabled={
                !replay &&
                (!ready || changed || !platform || !allowed.includes(platform))
              }
              onClick={() => {
                if (pending) return
                if (replay && submit.variables) submit.mutate(submit.variables)
                else if (platform)
                  submit.mutate({
                    key: crypto.randomUUID(),
                    body: {
                      platform,
                      product_ids: selection.map(({ id }) => id),
                    },
                  })
              }}
            >
              {replay ? "重新发送" : "确认上架"}
            </LoadingButton>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
