import { useIsMutating, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { MessagesSquare } from "lucide-react"
import { useEffect, useState } from "react"
import { type SessionPublic, SupportService } from "@/client"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { Conversation } from "@/components/Support/Conversation"
import { NewSession, Sessions } from "@/components/Support/Sessions"
import { BRAND_NAME } from "@/lib/brand"

export const Route = createFileRoute("/_layout/support")({
  component: Support,
  head: () => ({ meta: [{ title: `AI 智能客服 · ${BRAND_NAME}` }] }),
})

const limit = 10

function Support() {
  const { user } = Route.useRouteContext()
  const client = useQueryClient()
  const [page, setPage] = useState(1)
  const [selected, select] = useState<SessionPublic>()
  const key = ["support", user.id, "sessions"]
  const query = { skip: (page - 1) * limit, limit }
  const sessions = useQuery({
    queryKey: [...key, query],
    queryFn: async ({ signal }) =>
      (await SupportService.readSessions({ query, signal })).data,
  })
  const sending =
    useIsMutating({ mutationKey: ["support", user.id, "send"] }) > 0
  const list = sessions.data?.data
  const first = list?.[0]
  // Pin the first conversation so a background refetch can't redirect a draft.
  useEffect(() => {
    if (!selected && first) select(first)
  }, [first, selected])
  const active = list?.find((s) => s.id === selected?.id) ?? selected ?? first

  function showLatest(session: SessionPublic) {
    select(session)
    setPage(1)
    client.invalidateQueries({ queryKey: key })
  }

  return (
    <div className="space-y-6" lang="zh-CN">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">AI 智能客服</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            根据知识库与商品资料回答买家问题。会话仅本人可见。
          </p>
        </div>
        <NewSession onCreated={showLatest} disabled={sending} />
      </div>
      <div className="grid min-w-0 overflow-hidden rounded-xl border bg-card lg:h-[max(34rem,calc(100dvh-15rem))] lg:grid-cols-[17rem_minmax(0,1fr)]">
        <section
          aria-label="我的会话"
          className="flex min-h-0 min-w-0 flex-col gap-3 border-b bg-muted/20 p-3 lg:border-r lg:border-b-0"
        >
          <h2 className="px-2 text-sm font-medium">我的会话</h2>
          <QueryState
            query={sessions}
            empty={sessions.data?.count === 0 ? "暂无会话" : undefined}
          >
            {list && (
              <Sessions
                sessions={list}
                activeId={active?.id}
                onSelect={select}
                disabled={sending}
              />
            )}
            {sessions.data && sessions.data.count > limit && (
              <Pagination
                label="会话分页"
                page={page}
                count={sessions.data.count}
                pageSize={limit}
                onChange={setPage}
                disabled={sending}
              />
            )}
          </QueryState>
        </section>
        {active ? (
          <Conversation
            key={active.id}
            session={active}
            userId={user.id}
            onUpdate={showLatest}
          />
        ) : (
          <div className="flex min-h-64 flex-col items-center justify-center gap-3 p-6 text-center text-sm text-muted-foreground">
            <MessagesSquare className="size-10 text-primary" />
            {sessions.data?.count === 0
              ? "新建会话，开始接待买家"
              : "选择会话，查看问答记录"}
          </div>
        )}
      </div>
    </div>
  )
}
