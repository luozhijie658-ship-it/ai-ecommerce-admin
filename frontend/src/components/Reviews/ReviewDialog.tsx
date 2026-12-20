import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { useEffect, useState } from "react"
import { toast } from "sonner"
import {
  type ComparisonOverview,
  type QueueEntry,
  type ReviewDecision,
  ReviewsService,
} from "@/client"
import {
  money,
  providers,
  showError,
  time,
} from "@/components/Automation/common"
import { QueryState } from "@/components/Automation/QueryState"
import { Snapshots } from "@/components/Comparison/ComparisonPanel"
import { summaryQuery } from "@/components/Comparison/comparison"
import { Flags, PriceSummary } from "@/components/Comparison/PriceSummary"
import { ProductImage } from "@/components/Products/ProductImage"
import {
  productQuery,
  refreshProductLists,
} from "@/components/Products/products"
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { ReviewHistory } from "./ReviewHistory"

export function QuoteStatus({ summary }: { summary: ComparisonOverview }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted-foreground xl:flex-col xl:items-start">
      <Flags summary={summary} />
      {summary.min_price == null && <span>暂无有效报价</span>}
      {summary.run_status === "partial" && <span>部分采集失败</span>}
      {summary.run_status === "failed" && (
        <span className="text-destructive">采集失败</span>
      )}
      <span>
        {providers[summary.provider]}报价 ·{" "}
        {summary.refreshed_at ? time(summary.refreshed_at) : "尚未刷新"}
      </span>
      {summary.active_run_id && <span>刷新中</span>}
    </div>
  )
}

export function ReviewDialog({
  entry,
  admin,
  onClose,
}: {
  entry: QueueEntry
  admin: boolean
  onClose: () => void
}) {
  const id = entry.product_id
  const client = useQueryClient()
  const [comment, setComment] = useState("")
  const detail = useQuery(productQuery(id))
  const product = detail.data
  const summary = useQuery({
    ...summaryQuery(id),
    refetchInterval: ({ state }) =>
      !state.error && state.data?.active_run_id ? 1500 : false,
  })

  // Keep the original queue item and version throughout the decision. Never
  // apply an opinion written for this version to a newer one on refetch.
  const stale =
    detail.isFetchedAfterMount &&
    product &&
    (product.status !== "pending_review" ||
      product.version !== entry.product_version)
  const missing =
    isAxiosError(detail.error) && detail.error.response?.status === 404
  useEffect(() => {
    if (stale || missing) refreshProductLists(client)
  }, [client, stale, missing])

  const decide = useMutation({
    mutationFn: (decision: ReviewDecision["decision"]) =>
      ReviewsService.decideReview({
        path: { product_id: id },
        body: {
          queue_id: entry.queue_id,
          expected_version: entry.product_version,
          decision,
          comment: comment.trim() || undefined,
        },
      }),
    onSuccess: ({ data }) => {
      toast.success(data.status === "approved" ? "审核已通过" : "商品已驳回")
      onClose()
    },
    onError: (error) => {
      showError(error)
      if (
        isAxiosError(error) &&
        [403, 404, 409].includes(error.response?.status ?? 0)
      ) {
        onClose()
      }
    },
    onSettled: () => {
      refreshProductLists(client)
      client.invalidateQueries({ queryKey: productQuery(id).queryKey })
    },
  })
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && !decide.isPending && onClose()}
    >
      <DialogContent
        showCloseButton={!decide.isPending}
        className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto sm:max-w-4xl"
      >
        <DialogHeader>
          <DialogTitle>{admin ? "审核商品" : "待审商品详情"}</DialogTitle>
          <DialogDescription className="break-all">
            商品 ID {id} · 送审版本 {entry.product_version}
          </DialogDescription>
        </DialogHeader>
        {stale || missing ? (
          <>
            <p role="alert" className="text-sm text-destructive">
              商品资料或状态已变化，请返回队列重新查看。
            </p>
            <Button onClick={onClose}>返回队列</Button>
          </>
        ) : (
          <QueryState
            query={{ ...detail, isPending: !detail.isFetchedAfterMount }}
          >
            {product && (
              <>
                <div className="flex items-center gap-3 text-sm">
                  <ProductImage
                    src={product.image_url}
                    alt="商品主图"
                    className="size-20 border"
                  />
                  <div className="min-w-0 space-y-1 break-all">
                    <h3 className="font-semibold">{product.name}</h3>
                    <p>
                      {product.category} · {product.source_platform} · 成本价{" "}
                      {money(product.cost_price)} · 售价{" "}
                      {money(product.sale_price)}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {time(entry.submitted_at)} 提交 · 提交人{" "}
                      {entry.submitted_by ?? "—"}
                    </p>
                  </div>
                </div>
                <Tabs defaultValue="comparison" className="min-w-0 gap-4">
                  <TabsList>
                    <TabsTrigger value="comparison">比价明细</TabsTrigger>
                    <TabsTrigger value="history">审核历史</TabsTrigger>
                  </TabsList>
                  <TabsContent value="comparison" className="min-w-0 space-y-3">
                    <QueryState query={summary}>
                      {summary.data && (
                        <>
                          <QuoteStatus summary={summary.data} />
                          <PriceSummary summary={summary.data} />
                          {summary.data.quotes.length > 0 && (
                            <Snapshots summary={summary.data} admin={admin} />
                          )}
                        </>
                      )}
                    </QueryState>
                  </TabsContent>
                  <TabsContent value="history">
                    <ReviewHistory productId={id} />
                  </TabsContent>
                </Tabs>
                {admin && (
                  <>
                    <div className="space-y-2 text-sm">
                      <div className="flex flex-wrap justify-between gap-1">
                        <label htmlFor="review-comment" className="font-medium">
                          审核意见
                        </label>
                        <span className="text-xs text-muted-foreground">
                          驳回须填写原因 · {comment.length}/500
                        </span>
                      </div>
                      <textarea
                        className="w-full rounded-md border border-input bg-transparent px-3 py-2 shadow-xs focus-visible:outline-ring dark:bg-input/30"
                        rows={2}
                        id="review-comment"
                        placeholder="填写审核意见或驳回原因"
                        maxLength={500}
                        value={comment}
                        disabled={decide.isPending}
                        onChange={(event) => setComment(event.target.value)}
                      />
                    </div>
                    <DialogFooter>
                      <LoadingButton
                        variant="destructive"
                        disabled={!comment.trim() || decide.isPending}
                        loading={
                          decide.isPending && decide.variables === "rejected"
                        }
                        onClick={() => decide.mutate("rejected")}
                      >
                        驳回
                      </LoadingButton>
                      <LoadingButton
                        disabled={decide.isPending}
                        loading={
                          decide.isPending && decide.variables === "approved"
                        }
                        onClick={() => decide.mutate("approved")}
                      >
                        审核通过
                      </LoadingButton>
                    </DialogFooter>
                  </>
                )}
              </>
            )}
          </QueryState>
        )}
      </DialogContent>
    </Dialog>
  )
}
