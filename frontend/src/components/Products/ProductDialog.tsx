import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { useEffect } from "react"
import { toast } from "sonner"

import { type ProductPublic, ProductsService } from "@/client"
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
import { ProductForm } from "./ProductForm"
import { ProductImage } from "./ProductImage"
import { ProductBadge } from "./ProductTable"
import { productError, productQuery, productTime } from "./products"

function Details({ product }: { product: ProductPublic }) {
  const fields = [
    ["类目", product.category],
    ["来源平台", product.source_platform],
    ["成本价", `¥${product.cost_price}`],
    ["售价", `¥${product.sale_price}`],
    ["创建时间", productTime.format(new Date(product.created_at))],
    ["更新时间", productTime.format(new Date(product.updated_at))],
  ]
  return (
    <>
      <div className="flex items-center gap-4">
        <ProductImage
          src={product.image_url}
          alt="商品主图"
          className="size-32 rounded-lg border"
        />
        <div className="space-y-2">
          <DialogDescription className="break-all text-base font-medium text-foreground">
            {product.name}
          </DialogDescription>
          <ProductBadge status={product.status} />
        </div>
      </div>
      <dl className="grid grid-cols-2 gap-4 border-t pt-4 text-sm">
        {fields.map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="mt-1 break-all">{value}</dd>
          </div>
        ))}
      </dl>
    </>
  )
}

interface ProductDialogProps {
  id: string
  mode: "detail" | "edit" | "delete"
  admin: boolean
  onClose: () => void
  onSaved: (product: ProductPublic) => void
}

export function ProductDialog({
  id,
  mode,
  admin,
  onClose,
  onSaved,
}: ProductDialogProps) {
  const client = useQueryClient()
  const detail = useQuery({ ...productQuery(id), refetchOnWindowFocus: false })
  const product = detail.data
  const missing =
    isAxiosError(detail.error) && detail.error.response?.status === 404
  const listed = product?.status === "listed"
  useEffect(() => {
    if (missing || (listed && mode !== "detail")) {
      client.invalidateQueries({ queryKey: ["products", "list"] })
    }
  }, [client, missing, listed, mode])

  const remove = useMutation({
    mutationFn: () => ProductsService.deleteProduct({ path: { id } }),
    onSuccess: () => {
      toast.success("商品已删除")
      onClose()
      client.removeQueries({ queryKey: productQuery(id).queryKey })
      client.invalidateQueries({ queryKey: ["products", "list"] })
    },
    onError: (error) => {
      const status = isAxiosError(error) && error.response?.status
      if (status === 409 || status === 404 || status === 403) {
        if (status !== 403) toast.error(productError(error))
        client.invalidateQueries({ queryKey: ["products", "list"] })
        if (status === 409) client.prefetchQuery(productQuery(id))
        onClose()
      }
    },
  })

  // Fetch the latest version before initializing editable fields or confirming a deletion.
  const loading = detail.isPending || !detail.isFetchedAfterMount
  if (!loading && product && !detail.isError && !listed && mode === "edit") {
    return <ProductForm product={product} onClose={onClose} onSaved={onSaved} />
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && !remove.isPending && onClose()}
    >
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>
            {mode === "delete"
              ? "删除商品"
              : mode === "edit"
                ? "编辑商品"
                : "商品详情"}
          </DialogTitle>
        </DialogHeader>
        {loading ? (
          <DialogDescription>正在获取商品资料…</DialogDescription>
        ) : detail.isError || !product ? (
          <>
            <DialogDescription role="alert">
              {productError(detail.error)}
            </DialogDescription>
            {!missing && (
              <Button variant="outline" onClick={() => detail.refetch()}>
                重试
              </Button>
            )}
          </>
        ) : mode === "detail" ? (
          <Details product={product} />
        ) : listed ? (
          <DialogDescription>商品已上架，请先下架再操作。</DialogDescription>
        ) : !admin ? (
          <DialogDescription>仅管理员可以删除商品。</DialogDescription>
        ) : (
          <>
            <DialogDescription className="break-all">
              确定删除「{product.name}」吗？删除后将无法恢复。
            </DialogDescription>
            {remove.isError && (
              <p role="alert" className="text-sm text-destructive">
                {productError(remove.error)}
              </p>
            )}
            <DialogFooter>
              <Button
                variant="outline"
                onClick={onClose}
                disabled={remove.isPending}
              >
                取消
              </Button>
              <LoadingButton
                variant="destructive"
                loading={remove.isPending}
                onClick={() => remove.mutate()}
              >
                确认删除
              </LoadingButton>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}
