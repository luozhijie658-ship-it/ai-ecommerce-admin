import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { useEffect } from "react"
import { toast } from "sonner"

import { type ProductPublic, ProductsService } from "@/client"
import { ComparisonPanel } from "@/components/Comparison/ComparisonPanel"
import { ReviewHistory } from "@/components/Reviews/ReviewHistory"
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
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { ProductForm } from "./ProductForm"
import { ProductImage } from "./ProductImage"
import { ProductBadge, RejectionReason } from "./ProductTable"
import {
  productError,
  productQuery,
  productTime,
  refreshProductLists,
} from "./products"

function Details({ product }: { product: ProductPublic }) {
  const fields = [
    ["类目", product.category],
    ["来源平台", product.source_platform],
    ["成本价", `¥${product.cost_price}`],
    ["售价", `¥${product.sale_price}`],
    ["商品 ID", product.id],
    ["资料版本", String(product.version)],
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
          {product.status === "rejected" && (
            <RejectionReason productId={product.id} />
          )}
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
  mode: "detail" | "comparison" | "edit" | "delete"
  admin: boolean
  onClose: () => void
  onSaved?: (product: ProductPublic) => void
}

export function ProductDialog({
  id,
  mode,
  admin,
  onClose,
  onSaved = onClose,
}: ProductDialogProps) {
  const client = useQueryClient()
  const detail = useQuery({ ...productQuery(id), refetchOnWindowFocus: false })
  const product = detail.data
  const missing =
    isAxiosError(detail.error) && detail.error.response?.status === 404
  const listed = product?.status === "listed"
  const viewing = mode === "detail" || mode === "comparison"
  useEffect(() => {
    if (missing || (listed && !viewing)) {
      refreshProductLists(client)
    }
  }, [client, missing, listed, viewing])

  const remove = useMutation({
    mutationFn: () => ProductsService.deleteProduct({ path: { id } }),
    onSuccess: () => {
      toast.success("商品已删除")
      onClose()
      client.removeQueries({ queryKey: productQuery(id).queryKey })
      refreshProductLists(client)
    },
    onError: (error) => {
      const status = isAxiosError(error) && error.response?.status
      if (status === 409 || status === 404 || status === 403) {
        if (status !== 403) toast.error(productError(error))
        refreshProductLists(client)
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
      <DialogContent
        className={
          viewing
            ? "max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto sm:max-w-4xl"
            : "max-h-[calc(100dvh-2rem)] overflow-y-auto"
        }
      >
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
          <>
            <DialogDescription className="sr-only" role="status">
              正在获取商品资料…
            </DialogDescription>
            <div className="flex items-center gap-4" aria-hidden="true">
              <Skeleton className="size-24 rounded-lg" />
              <div className="flex-1 space-y-3">
                <Skeleton className="h-4 w-2/3" />
                <Skeleton className="h-3 w-1/2" />
                <Skeleton className="h-5 w-16 rounded-full" />
              </div>
            </div>
          </>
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
        ) : viewing ? (
          <Tabs defaultValue={mode} className="min-w-0 gap-4">
            <TabsList aria-label="商品详情">
              <TabsTrigger value="detail">商品资料</TabsTrigger>
              <TabsTrigger value="comparison">自动比价</TabsTrigger>
              <TabsTrigger value="reviews">审核历史</TabsTrigger>
            </TabsList>
            <TabsContent value="detail" className="space-y-4">
              <Details product={product} />
            </TabsContent>
            <TabsContent value="comparison" className="min-w-0 space-y-4">
              <DialogDescription className="break-all text-base font-medium text-foreground">
                {product.name}
              </DialogDescription>
              <ComparisonPanel productId={id} admin={admin} />
            </TabsContent>
            <TabsContent value="reviews" className="min-w-0 space-y-4">
              <DialogDescription className="break-all">
                {product.name}
              </DialogDescription>
              <ReviewHistory productId={id} />
            </TabsContent>
          </Tabs>
        ) : listed ? (
          <DialogDescription>商品已上架，请先下架再操作。</DialogDescription>
        ) : !admin ? (
          <DialogDescription>仅管理员可以删除商品。</DialogDescription>
        ) : (
          <>
            <DialogDescription className="break-all">
              确定删除「{product.name}
              」吗？删除后将无法恢复。有订单历史的商品无法删除。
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
