import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { isAxiosError } from "axios"
import { ChevronLeft, ChevronRight, Plus, Search } from "lucide-react"
import { useEffect, useState } from "react"
import { toast } from "sonner"
import {
  type ProductPublic,
  type ProductStatus,
  ProductsService,
  ReviewsService,
} from "@/client"
import { EmptyState } from "@/components/Common/EmptyState"
import { ProductDialog } from "@/components/Products/ProductDialog"
import { ProductForm } from "@/components/Products/ProductForm"
import { ProductTable } from "@/components/Products/ProductTable"
import {
  productError,
  productQuery,
  refreshProductLists,
  statuses,
} from "@/components/Products/products"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { ListSkeleton } from "@/components/ui/skeleton"
import useAuth from "@/hooks/useAuth"
import { BRAND_NAME } from "@/lib/brand"
import { cn } from "@/lib/utils"

export const Route = createFileRoute("/_layout/products")({
  component: Products,
  head: () => ({ meta: [{ title: `商品库管理 · ${BRAND_NAME}` }] }),
})

const pageSize = 20
const statusOptions = [undefined, ...(Object.keys(statuses) as ProductStatus[])]
const emptyFields = { q: "", category: "", source_platform: "" }
type Filters = Partial<typeof emptyFields> & { status?: ProductStatus }
type DialogState =
  | { mode: "create" }
  | { mode: "detail" | "edit" | "delete"; id: string }

function Products() {
  const { user } = useAuth()
  const admin = user?.role === "admin"
  const client = useQueryClient()
  const [fields, setFields] = useState(emptyFields)
  const [filters, setFilters] = useState<Filters>({})
  const [page, setPage] = useState(1)
  const [dialog, setDialog] = useState<DialogState>()
  const query = { ...filters, skip: (page - 1) * pageSize, limit: pageSize }
  const list = useQuery({
    queryKey: ["products", "list", query],
    queryFn: async ({ signal }) =>
      (await ProductsService.readProducts({ query, signal })).data,
  })
  const count = list.data?.count
  const pages = Math.max(1, Math.ceil((count ?? 0) / pageSize))

  useEffect(() => {
    if (count !== undefined && page > pages) setPage(pages)
  }, [count, pages, page])

  function search(status: ProductStatus | undefined) {
    setFilters({
      q: fields.q.trim() || undefined,
      category: fields.category.trim() || undefined,
      source_platform: fields.source_platform.trim() || undefined,
      status,
    })
    setPage(1)
  }

  function reset() {
    setFields(emptyFields)
    setFilters({})
    setPage(1)
  }

  const refresh = () => refreshProductLists(client)
  function saved(product: ProductPublic) {
    client.setQueryData(productQuery(product.id).queryKey, product)
    toast.success(
      dialog?.mode === "create"
        ? "已新增商品，等待审核"
        : product.status === "pending_review"
          ? "商品已保存，等待审核"
          : product.status === "rejected"
            ? "修改已暂存，请确认资料后提交重审"
            : "商品已保存",
    )
    if (dialog?.mode === "create") reset()
    setDialog(undefined)
    refresh()
  }

  const changeStatus = useMutation({
    mutationFn: async ({ id, status, version }: ProductPublic) => {
      if (status === "rejected" || status === "delisted") {
        return (
          await ReviewsService.submitReview({
            path: { product_id: id },
            body: { expected_version: version },
          })
        ).data
      }
      if (status !== "approved" && status !== "listed") return
      return (
        await ProductsService.updateProductStatus({
          path: { id },
          body: { status: status === "approved" ? "listed" : "delisted" },
        })
      ).data
    },
    onSuccess: (data, product) => {
      if (!data) return
      if ("id" in data) {
        client.setQueryData(productQuery(data.id).queryKey, data)
        toast.success(`商品${statuses[data.status].label}`)
      } else {
        client.invalidateQueries({
          queryKey: productQuery(product.id).queryKey,
        })
        toast.success("商品已提交审核")
      }
    },
    onError: (error, product) => {
      const status = isAxiosError(error) && error.response?.status
      if (status !== 403) toast.error(productError(error))
      if (status === 409) client.prefetchQuery(productQuery(product.id))
      if (status === 404)
        client.removeQueries({ queryKey: productQuery(product.id).queryKey })
    },
    onSettled: refresh,
  })

  const hasFilters = Object.values(filters).some(Boolean)
  return (
    <div className="space-y-6" lang="zh-CN">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">商品库管理</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            勾选已通过的商品可发起自动上架。手动上架和下架只登记本地状态。
          </p>
        </div>
        <Button onClick={() => setDialog({ mode: "create" })}>
          <Plus />
          新增商品
        </Button>
      </div>

      <div className="space-y-4">
        <fieldset
          className="flex gap-5 overflow-x-auto border-b sm:gap-7"
          aria-label="商品状态"
        >
          {statusOptions.map((status) => (
            <button
              type="button"
              key={status ?? "all"}
              aria-pressed={filters.status === status}
              className={cn(
                "shrink-0 border-b-2 pb-3 pt-1 text-sm font-medium transition-colors",
                filters.status === status
                  ? "border-primary text-primary"
                  : "border-transparent text-muted-foreground hover:text-foreground",
              )}
              onClick={() => search(status)}
            >
              {status ? statuses[status].label : "全部"}
            </button>
          ))}
        </fieldset>
        <form
          aria-label="搜索商品"
          className="grid grid-cols-2 gap-3 lg:flex"
          onSubmit={(e) => {
            e.preventDefault()
            search(filters.status)
          }}
        >
          <div className="relative col-span-2 lg:flex-1">
            <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-muted-foreground" />
            <Input
              type="search"
              className="pl-9"
              aria-label="商品名称"
              placeholder="搜索商品名称"
              maxLength={255}
              value={fields.q}
              onChange={(e) => setFields({ ...fields, q: e.target.value })}
            />
          </div>
          <Input
            aria-label="类目"
            placeholder="类目"
            className="lg:w-36"
            maxLength={100}
            value={fields.category}
            onChange={(e) => setFields({ ...fields, category: e.target.value })}
          />
          <Input
            aria-label="来源平台"
            placeholder="来源平台"
            className="lg:w-36"
            maxLength={100}
            value={fields.source_platform}
            onChange={(e) =>
              setFields({ ...fields, source_platform: e.target.value })
            }
          />
          <Button type="submit" variant="secondary">
            搜索
          </Button>
          <Button type="button" variant="outline" onClick={reset}>
            重置
          </Button>
        </form>
      </div>

      {list.isPending ? (
        <ListSkeleton label="正在加载商品…" />
      ) : list.isError ? (
        <div
          role="alert"
          className="space-y-4 rounded-lg border py-16 text-center text-sm"
        >
          <p>{productError(list.error)}</p>
          <Button variant="outline" onClick={() => list.refetch()}>
            重试
          </Button>
        </div>
      ) : count === 0 ? (
        <EmptyState
          title={hasFilters ? "没有匹配的商品" : "商品库暂无商品"}
          description={
            hasFilters ? undefined : "点击「新增商品」录入第一件商品。"
          }
        >
          {hasFilters && (
            <Button variant="outline" onClick={reset}>
              清除筛选
            </Button>
          )}
        </EmptyState>
      ) : (
        <div className="space-y-4">
          <ProductTable
            key={JSON.stringify(query)}
            products={list.data.data}
            admin={admin}
            updating={changeStatus.isPending}
            onChangeStatus={(product) => changeStatus.mutate(product)}
            onOpen={(mode, id) => setDialog({ mode, id })}
          />
          <nav
            aria-label="商品分页"
            className="flex items-center justify-between text-sm text-muted-foreground"
          >
            <span aria-live="polite">共 {count} 件商品</span>
            <div className="flex items-center gap-3">
              <Button
                size="icon-sm"
                variant="outline"
                aria-label="上一页"
                disabled={page <= 1}
                onClick={() => setPage(page - 1)}
              >
                <ChevronLeft />
              </Button>
              <span className="tabular-nums">
                {page} / {pages}
              </span>
              <Button
                size="icon-sm"
                variant="outline"
                aria-label="下一页"
                disabled={page >= pages}
                onClick={() => setPage(page + 1)}
              >
                <ChevronRight />
              </Button>
            </div>
          </nav>
        </div>
      )}

      {dialog?.mode === "create" ? (
        <ProductForm onClose={() => setDialog(undefined)} onSaved={saved} />
      ) : (
        dialog && (
          <ProductDialog
            id={dialog.id}
            mode={dialog.mode}
            admin={admin}
            onClose={() => setDialog(undefined)}
            onSaved={saved}
          />
        )
      )}
    </div>
  )
}
