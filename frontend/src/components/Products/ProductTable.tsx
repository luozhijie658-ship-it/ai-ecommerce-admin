import type { ProductPublic, ProductStatus } from "@/client"
import { Button } from "@/components/ui/button"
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
  return (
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
          return (
            <TableRow
              key={id}
              className="max-xl:grid max-xl:grid-cols-[1fr_auto] max-xl:items-center max-xl:gap-y-3 max-xl:p-4 max-xl:[&>td]:p-0"
            >
              <TableCell className="min-w-0">
                <button
                  type="button"
                  className="flex w-full items-center gap-3 text-left hover:text-primary"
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
                <span className="xl:hidden">成本价　</span>¥{product.cost_price}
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
                <div className="flex justify-end gap-1">
                  {status !== "listed" && (
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={updating}
                      onClick={() => onOpen("edit", id)}
                    >
                      编辑
                    </Button>
                  )}
                  {(admin || status !== "pending_review") && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="text-teal-700 dark:text-teal-300"
                      disabled={updating}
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
                      disabled={updating}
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
  )
}
