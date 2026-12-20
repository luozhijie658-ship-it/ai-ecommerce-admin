import { BookOpenText, Bot, Headset, Package, UserRound } from "lucide-react"
import { useLayoutEffect, useRef } from "react"
import type { Citation, MessagePublic } from "@/client"
import { time } from "@/components/Automation/common"
import { Badge } from "@/components/ui/badge"
import { cn } from "@/lib/utils"

function Source({ source }: { source: Citation }) {
  const product = source.source_type === "product"
  const Icon = product ? Package : BookOpenText
  return (
    <li
      data-testid="support-citation"
      className="space-y-1.5 border-l-2 border-primary/50 pl-3 text-xs"
    >
      <div className="flex flex-wrap items-center gap-1.5">
        <Icon className="size-3.5 text-primary" />
        <span>
          {product
            ? "商品"
            : source.source_type === "policy"
              ? "平台规则"
              : "售后 FAQ"}
        </span>
        <span className="font-medium">{source.title}</span>
        <span className="text-muted-foreground">
          v{product ? source.version : source.document_version}
        </span>
      </div>
      {product && (
        <p className="text-muted-foreground">商品 ID　{source.product_id}</p>
      )}
      <blockquote className="whitespace-pre-wrap leading-relaxed text-muted-foreground">
        {source.snippet}
      </blockquote>
    </li>
  )
}

function Message({ message }: { message: MessagePublic }) {
  const buyer = message.role === "user"
  const handoff = message.outcome === "handoff"
  const Icon = buyer ? UserRound : Bot

  return (
    <li
      data-testid="support-message"
      className={cn("flex flex-col gap-2", buyer && "items-end")}
    >
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <Icon className="size-4" />
        <span className="font-medium text-foreground">
          {buyer ? "买家" : "AI 客服"}
        </span>
        {message.provider && (
          <Badge variant="secondary">
            {message.provider === "mock" ? "模拟" : "OpenAI 兼容"}
          </Badge>
        )}
        <time dateTime={message.created_at}>{time(message.created_at)}</time>
      </div>
      <div
        className={cn(
          "w-fit max-w-full space-y-3 rounded-xl border px-4 py-3 text-sm leading-relaxed [overflow-wrap:anywhere] sm:max-w-[90%]",
          buyer && "rounded-tr-sm border-primary/20 bg-primary/10",
          !buyer && "rounded-tl-sm bg-muted/40",
          handoff &&
            "border-amber-500/50 bg-amber-500/10 text-amber-900 dark:text-amber-200",
        )}
      >
        {handoff && (
          <Badge className="bg-amber-600 text-white dark:bg-amber-400 dark:text-amber-950">
            <Headset />
            建议转人工
          </Badge>
        )}
        <p className="whitespace-pre-wrap">{message.content}</p>
        {buyer && message.product_id && (
          <p className="text-xs text-muted-foreground">
            商品 ID　{message.product_id}
          </p>
        )}
        {message.citations.length > 0 && (
          <div className="space-y-2 border-t pt-3">
            <p className="text-xs font-medium">引用来源 · 回答时快照</p>
            <ul className="space-y-3">
              {message.citations.map((source) => (
                <Source
                  key={
                    source.source_type === "product"
                      ? source.product_id
                      : source.chunk_id
                  }
                  source={source}
                />
              ))}
            </ul>
          </div>
        )}
      </div>
    </li>
  )
}

export function Messages({
  messages,
  latest,
}: {
  messages: MessagePublic[]
  latest: boolean
}) {
  const list = useRef<HTMLOListElement>(null)
  const lastId = messages[messages.length - 1]?.id

  useLayoutEffect(() => {
    const element = list.current
    if (!element || !lastId) return
    if (!latest) {
      element.scrollTop = 0
      return
    }
    // Keep the newest answer visible across viewport changes unless the reader scrolls up.
    let follow = true
    function trackScroll() {
      if (element) {
        follow =
          element.scrollHeight - element.scrollTop - element.clientHeight < 2
      }
    }
    element.scrollTop = element.scrollHeight
    const observer = new ResizeObserver(() => {
      if (follow) element.scrollTop = element.scrollHeight
    })
    observer.observe(element)
    element.addEventListener("scroll", trackScroll)
    return () => {
      observer.disconnect()
      element.removeEventListener("scroll", trackScroll)
    }
  }, [lastId, latest])

  return (
    <ol
      ref={list}
      aria-label="问答记录"
      aria-live="polite"
      className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4 sm:p-5"
    >
      {messages.map((message) => (
        <Message key={message.id} message={message} />
      ))}
    </ol>
  )
}
