import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { MessageCircleQuestion, Package, Send, X } from "lucide-react"
import { useState } from "react"
import {
  type ProductPublic,
  type Question,
  type SessionPublic,
  SupportService,
} from "@/client"
import { automationError } from "@/components/Automation/common"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { useIdempotencyKey } from "@/components/Automation/useIdempotencyKey"
import { Button } from "@/components/ui/button"
import { LoadingButton } from "@/components/ui/loading-button"
import { Skeleton } from "@/components/ui/skeleton"
import { Messages } from "./Messages"
import { ProductDialog } from "./ProductDialog"

const limit = 10
function lastPage(turns: number) {
  return Math.max(1, Math.ceil((turns * 2) / limit))
}

function questionError(error: unknown) {
  if (isAxiosError(error) && error.response) {
    const { status, data } = error.response
    if (status === 409) return "会话记录有变动，请核对最新问答后再发送。"
    if ([502, 503, 504].includes(status) && typeof data?.detail === "string")
      return data.detail
  }
  return automationError(error)
}

export function Conversation({
  session,
  userId,
  onUpdate,
}: {
  session: SessionPublic
  userId: string
  onUpdate: (session: SessionPublic) => void
}) {
  const [page, setPage] = useState<number>()
  const [question, setQuestion] = useState("")
  const [product, setProduct] = useState<ProductPublic>()
  const [choosing, setChoosing] = useState(false)
  const client = useQueryClient()
  const { keyFor, reset } = useIdempotencyKey()
  const path = { session_id: session.id }
  const historyKey = ["support", userId, "messages", session.id]
  const current = page ?? lastPage(session.last_turn)
  const query = { skip: (current - 1) * limit, limit }
  const history = useQuery({
    queryKey: [...historyKey, query],
    queryFn: async ({ signal }) =>
      (await SupportService.readMessages({ path, query, signal })).data,
  })

  const send = useMutation({
    mutationKey: ["support", userId, "send"],
    mutationFn: (body: Question) =>
      SupportService.sendQuestion({
        path,
        headers: { "Idempotency-Key": keyFor(body) },
        body,
      }),
    onSuccess: ({ data: { answer } }) => {
      reset()
      setQuestion("")
      setProduct(undefined)
      setPage(lastPage(answer.turn_no))
      onUpdate({
        ...session,
        last_turn: answer.turn_no,
        updated_at: answer.created_at,
      })
      return client.invalidateQueries({ queryKey: historyKey })
    },
    onError: (error) => {
      if (isAxiosError(error) && error.response?.status === 409) {
        reset()
        setPage(undefined)
        onUpdate(session)
        return client.invalidateQueries({ queryKey: historyKey })
      }
    },
  })

  function submit() {
    if (!question.trim() || send.isPending || !history.isSuccess) return
    send.mutate({ question: question.trim(), product_id: product?.id })
  }

  const count = history.data?.count
  return (
    <section
      aria-label="客服对话台"
      className="flex h-[max(32rem,70dvh)] min-h-0 min-w-0 flex-col lg:h-full"
    >
      <div className="space-y-2 border-b px-4 py-3">
        <h2 className="truncate font-medium" title={session.title}>
          {session.title}
        </h2>
        {count != null && count > limit && (
          <Pagination
            label="消息分页"
            page={current}
            pageSize={limit}
            count={count}
            onChange={setPage}
            disabled={send.isPending}
          />
        )}
      </div>
      <div className="flex min-h-0 flex-1 flex-col justify-center">
        <QueryState
          query={history}
          loading={
            <div
              role="status"
              className="flex flex-1 flex-col justify-end gap-5 p-4"
            >
              <span className="sr-only">正在加载对话…</span>
              <Skeleton className="h-11 w-1/3 self-end rounded-lg rounded-tr-sm" />
              <Skeleton className="h-20 w-2/3 rounded-lg rounded-tl-sm" />
            </div>
          }
        >
          {history.data &&
            (history.data.count === 0 ? (
              <div className="grid justify-items-center gap-2 p-4 text-center text-sm text-muted-foreground">
                <MessageCircleQuestion className="mb-1 size-9 text-primary" />
                <p className="font-medium text-foreground">
                  输入买家问题，开始咨询
                </p>
                <p>询问价格或库存时，可选择具体商品。</p>
              </div>
            ) : (
              <Messages
                messages={history.data.data}
                latest={current * limit >= history.data.count}
              />
            ))}
        </QueryState>
      </div>
      <form
        aria-label="发送问题"
        className="space-y-2 border-t p-3 sm:p-4"
        onSubmit={(event) => {
          event.preventDefault()
          submit()
        }}
      >
        {send.isError && (
          <p role="alert" className="text-sm text-destructive">
            {questionError(send.error)}
          </p>
        )}
        {send.isPending && (
          <p role="status" className="text-sm text-muted-foreground">
            正在处理提问…
          </p>
        )}
        <textarea
          aria-label="买家提问"
          rows={2}
          maxLength={1000}
          required
          value={question}
          className="block w-full resize-none rounded-md border bg-transparent px-3 py-2 text-sm shadow-xs outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40 disabled:opacity-60"
          disabled={send.isPending}
          onChange={(event) => {
            setQuestion(event.target.value)
            if (send.isError) send.reset()
          }}
          onKeyDown={(event) => {
            if (
              event.key === "Enter" &&
              (event.ctrlKey || event.metaKey) &&
              !event.nativeEvent.isComposing
            ) {
              event.preventDefault()
              submit()
            }
          }}
          placeholder="输入买家提问，按 Ctrl / ⌘ + Enter 发送"
        />
        <div className="flex items-center gap-2">
          {product ? (
            <div className="flex min-w-0 items-center gap-1 rounded-md bg-muted pl-2 text-sm">
              <Package className="size-4 shrink-0" />
              <span className="truncate" title={product.id}>
                {product.name}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="取消关联商品"
                disabled={send.isPending}
                onClick={() => {
                  setProduct(undefined)
                  if (send.isError) send.reset()
                }}
              >
                <X />
              </Button>
            </div>
          ) : (
            <Button
              type="button"
              variant="outline"
              disabled={send.isPending}
              onClick={() => setChoosing(true)}
            >
              <Package />
              选择商品
            </Button>
          )}
          <span className="ml-auto text-xs text-muted-foreground tabular-nums">
            {question.length}/1000
          </span>
          <LoadingButton
            type="submit"
            loading={send.isPending}
            disabled={!question.trim() || !history.isSuccess}
          >
            {!send.isPending && <Send />}发送
          </LoadingButton>
        </div>
      </form>
      {choosing && (
        <ProductDialog
          onClose={() => setChoosing(false)}
          onSelect={(item) => {
            setProduct(item)
            setChoosing(false)
            if (send.isError) send.reset()
          }}
        />
      )}
    </section>
  )
}
