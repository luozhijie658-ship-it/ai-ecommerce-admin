import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import { z } from "zod"
import { type ReviewPublic, ReviewsService } from "@/client"
import { time } from "@/components/Automation/common"
import { FilterSelect } from "@/components/Automation/FilterSelect"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { ProductBadge } from "@/components/Products/ProductTable"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"

const pageSize = 10

// History remains addressable by the original UUID after deletion.
export function HistoryDialog({
  initialId,
  onClose,
}: {
  initialId: string
  onClose: () => void
}) {
  const [productId, setProductId] = useState(initialId)
  const [invalid, setInvalid] = useState(false)
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto sm:max-w-3xl">
        <DialogHeader>
          <DialogTitle>审核历史</DialogTitle>
          <DialogDescription>
            按商品 ID 查询，已删除的商品仍可查看审核记录。
          </DialogDescription>
        </DialogHeader>
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            const id = new FormData(event.currentTarget)
              .get("id")
              ?.toString()
              .trim()
            const result = z.guid().safeParse(id)
            setInvalid(!result.success)
            if (result.success) setProductId(result.data)
          }}
        >
          <Input
            name="id"
            aria-label="商品 ID"
            placeholder="输入商品 ID"
            defaultValue={initialId}
            aria-invalid={invalid}
            onChange={() => {
              setProductId("")
              setInvalid(false)
            }}
            required
          />
          <Button type="submit">查询</Button>
        </form>
        {invalid && (
          <p role="alert" className="text-sm text-destructive">
            请输入完整的商品 UUID。
          </p>
        )}
        {productId && <ReviewHistory key={productId} productId={productId} />}
      </DialogContent>
    </Dialog>
  )
}

export function ReviewHistory({ productId }: { productId: string }) {
  const [page, setPage] = useState(1)
  const [decision, setDecision] = useState<ReviewPublic["decision"]>()
  const query = { decision, skip: (page - 1) * pageSize, limit: pageSize }
  const history = useQuery({
    queryKey: ["reviews", "history", productId, query],
    queryFn: async ({ signal }) =>
      (
        await ReviewsService.readReviewHistory({
          path: { product_id: productId },
          query,
          signal,
        })
      ).data,
  })

  return (
    <div className="min-w-0 space-y-4">
      <FilterSelect
        label="审核结果"
        all="全部结果"
        value={decision}
        options={{ approved: "已通过", rejected: "已驳回" }}
        onChange={(value) => {
          setDecision(value)
          setPage(1)
        }}
      />
      <QueryState
        query={history}
        empty={history.data?.count === 0 ? "暂无审核记录" : undefined}
      >
        <ol aria-label="审核记录" className="divide-y rounded-lg border">
          {history.data?.data.map((record) => (
            <li className="space-y-3 p-4 text-sm" key={record.id}>
              <div className="flex flex-wrap items-center gap-2">
                <ProductBadge status={record.decision} />
                <span className="text-muted-foreground">
                  送审版本 {record.product_version}
                </span>
              </div>
              <p className="whitespace-pre-wrap break-all">
                {record.comment || "未填写审核意见"}
              </p>
              <dl className="grid gap-3 text-xs sm:grid-cols-2">
                <div>
                  <dt className="text-muted-foreground">
                    提交人 · {time(record.submitted_at)}
                  </dt>
                  <dd className="mt-1 break-all">
                    {record.submitted_by ?? "—"}
                  </dd>
                </div>
                <div>
                  <dt className="text-muted-foreground">
                    审核人 · {time(record.reviewed_at)}
                  </dt>
                  <dd className="mt-1 break-all">
                    {record.reviewed_by ?? record.reviewer_ref}
                    {!record.reviewed_by && "（账号已删除）"}
                  </dd>
                </div>
              </dl>
            </li>
          ))}
        </ol>
        <Pagination
          label="审核历史分页"
          page={page}
          pageSize={pageSize}
          count={history.data?.count ?? 0}
          onChange={setPage}
        />
      </QueryState>
    </div>
  )
}
