import { useQuery } from "@tanstack/react-query"
import { Link, useNavigate } from "@tanstack/react-router"
import type { ProductPublic, ProductStatus } from "@/client"
import { ListingSubmit } from "@/components/Listing/ListingSubmit"
import { useListingSelection } from "@/components/Listing/listing"
import { latestRejectionQuery } from "@/components/Reviews/reviews"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { cn } from "@/lib/utils"
import { ProductImage } from "./ProductImage"
import { productTime, statuses } from "./products"

export function ProductBadge({ status }: { status: ProductStatus }) {
  const { color, label } = statuses[status]
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium",
        color,
      )}
    >
      <span className="size-1.5 rounded-full bg-current" />
      {label}
    </span>
  )
}

export function RejectionReason({ productId }: { productId: string }) {
  const reason = useQuery(latestRejectionQuery(productId))
  return (
    <div className="mt-1 whitespace-pre-wrap break-all text-xs text-destructive">
      {reason.isPending ? (
        "正在读取驳回原因…"
      ) : reason.isError ? (
        <Button variant="link" size="sm" onClick={() => reason.refetch()}>
          重新获取驳回原因
        </Button>
      ) : (
        `驳回原因：${reason.data?.comment ?? "暂无记录"}`
      )}
    </div>
  )
}

function ResubmitButton({
  product,
  disabled,
  onSubmit,
}: {
  product: ProductPublic
  disabled: boolean
  onSubmit: () => void
}) {
  const review = useQuery(latestRejectionQuery(product.id))
  // Rejection itself increments the reviewed version once. The server also
  // compares all six fields against its private snapshot to reject reverts.
  const modified =
    review.data && product.version > review.data.product_version + 1
  return (
    <Button
      variant="ghost"
      size="sm"
      disabled={disabled || !modified || review.isError}
      title={!modified ? "请先根据驳回原因修改并暂存商品资料" : undefined}
      onClick={onSubmit}
    >
      {statuses.rejected.action}
    </Button>
  )
}

interface ProductTableProps {
  products: ProductPublic[]
  admin: boolean
  updating: boolean
  onChangeStatus: (product: ProductPublic) => void
  onOpen: (mode: "detail" | "edit" | "delete", id: string) => void
}

export function ProductTable({
  products,
  admin,
  updating,
  onChangeStatus,
  onOpen,
}: ProductTableProps) {
  const navigate = useNavigate()
  const {
    availability,
    approved,
    chosen,
    canSelectAll,
    allChecked,
    selectAll,
    select,
  } = useListingSelection(products)
  return (
    <>
      {approved.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <label
            className="flex items-center gap-2 text-sm"
            htmlFor="list-products"
          >
            <Checkbox
              id="list-products"
              disabled={updating || !canSelectAll}
              checked={allChecked}
              onCheckedChange={(checked) => selectAll(checked === true)}
            />
            全选本页可自动上架商品
          </label>
          <ListingSubmit
            products={chosen}
            onSubmitted={({ batch_id }) => {
              selectAll(false)
              navigate({ to: "/listing", search: { batchId: batch_id } })
            }}
          />
        </div>
      )}
      <Table aria-label="商品列表">
        <TableHeader className="max-xl:sr-only">
          <TableRow>
            <TableHead>商品名称 / 类目</TableHead>
            <TableHead>来源平台</TableHead>
            <TableHead className="text-right">成本价</TableHead>
            <TableHead className="text-right">售价</TableHead>
            <TableHead>状态</TableHead>
            <TableHead>更新时间</TableHead>
            <TableHead className="text-right">操作</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {products.map((product) => {
            const { id, status } = product
            const state = availability.get(id)
            const locked =
              updating || (status === "approved" && (!state || state.blocked))
            return (
              <TableRow
                key={id}
                className="max-xl:grid max-xl:grid-cols-[1fr_auto] max-xl:items-center max-xl:gap-y-3 max-xl:p-4 max-xl:[&>td]:p-0"
              >
                <TableCell className="min-w-0">
                  <div className="flex items-center gap-3">
                    {status === "approved" && (
                      <Checkbox
                        aria-label={`选择${product.name}`}
                        disabled={locked || !state?.platforms.length}
                        checked={chosen.includes(product)}
                        onCheckedChange={(checked) =>
                          select(product, checked === true)
                        }
                      />
                    )}
                    <button
                      type="button"
                      className="flex min-w-0 flex-1 items-center gap-3 text-left hover:text-primary"
                      onClick={() => onOpen("detail", id)}
                    >
                      <ProductImage
                        src={product.image_url}
                        alt=""
                        className="size-12 rounded-lg border"
                      />
                      <span className="min-w-0 xl:w-36 2xl:w-56">
                        <span
                          className="block truncate font-medium"
                          title={product.name}
                        >
                          {product.name}
                        </span>
                        <span
                          aria-hidden="true"
                          className="mt-1 block truncate text-xs text-muted-foreground"
                          title={product.category}
                        >
                          {product.category}
                        </span>
                      </span>
                    </button>
                  </div>
                  {status === "rejected" && (
                    <div className="max-w-64">
                      <RejectionReason productId={id} />
                    </div>
                  )}
                  {state?.reason && (
                    <Link
                      to="/listing"
                      search={{ productId: id }}
                      className="mt-1 block max-w-60 whitespace-normal text-xs text-muted-foreground hover:underline"
                    >
                      {state.reason} · 查看任务
                    </Link>
                  )}
                </TableCell>
                <TableCell className="max-xl:col-span-2">
                  <span className="text-muted-foreground xl:hidden">
                    来源平台　
                  </span>
                  <span
                    className="inline-block max-w-36 truncate align-bottom xl:max-w-24"
                    title={product.source_platform}
                  >
                    {product.source_platform}
                  </span>
                </TableCell>
                <TableCell className="tabular-nums text-muted-foreground xl:text-right">
                  <span className="xl:hidden">成本价　</span>¥
                  {product.cost_price}
                </TableCell>
                <TableCell className="text-right font-semibold tabular-nums">
                  <span className="font-normal text-muted-foreground xl:hidden">
                    售价　
                  </span>
                  ¥{product.sale_price}
                </TableCell>
                <TableCell className="max-xl:col-start-2 max-xl:row-start-1 max-xl:text-right">
                  <ProductBadge status={status} />
                </TableCell>
                <TableCell className="text-xs text-muted-foreground max-xl:col-span-2">
                  <span className="xl:hidden">更新于 </span>
                  <time dateTime={product.updated_at}>
                    {productTime.format(new Date(product.updated_at))}
                  </time>
                </TableCell>
                <TableCell className="max-xl:col-span-2">
                  <div className="flex flex-wrap justify-end gap-1">
                    {status !== "listed" && (
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={locked}
                        onClick={() => onOpen("edit", id)}
                      >
                        编辑
                      </Button>
                    )}
                    {status === "pending_review" ? (
                      admin && (
                        <Button variant="ghost" size="sm" asChild>
                          <Link to="/reviews" search={{ productId: id }}>
                            去审核
                          </Link>
                        </Button>
                      )
                    ) : status === "rejected" ? (
                      <ResubmitButton
                        product={product}
                        disabled={updating}
                        onSubmit={() => onChangeStatus(product)}
                      />
                    ) : (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-teal-700 dark:text-teal-300"
                        disabled={locked}
                        onClick={() => onChangeStatus(product)}
                      >
                        {statuses[status].action}
                      </Button>
                    )}
                    {admin && status !== "listed" && (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-destructive hover:text-destructive"
                        disabled={locked}
                        onClick={() => onOpen("delete", id)}
                      >
                        删除
                      </Button>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
    </>
  )
}
