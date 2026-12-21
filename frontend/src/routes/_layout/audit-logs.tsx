import { hashKey, useQuery } from "@tanstack/react-query"
import { createFileRoute, Navigate, redirect } from "@tanstack/react-router"
import { RotateCcw, Search } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { AuditLogsService } from "@/client"
import { AuditTable } from "@/components/AuditLogs/AuditTable"
import { type AuditFilters, ExportCsv } from "@/components/AuditLogs/ExportCsv"
import { actions, resources } from "@/components/AuditLogs/labels"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { isLoggedIn } from "@/hooks/useAuth"
import { BRAND_NAME } from "@/lib/brand"
import { currentUserQuery } from "@/lib/session"

export const Route = createFileRoute("/_layout/audit-logs")({
  beforeLoad: ({ context, preload }) => {
    if (context.user.role !== "admin") {
      if (!preload) toast.error("没有权限查看审计日志", { id: "access-denied" })
      throw redirect({ to: "/", replace: true })
    }
  },
  component: AuditLogs,
  head: () => ({ meta: [{ title: `审计日志 · ${BRAND_NAME}` }] }),
})

function AuditLogs() {
  const session = useQuery({ ...currentUserQuery, enabled: isLoggedIn() })
  if (!isLoggedIn()) return <Navigate to="/login" replace />
  if (session.isError) {
    return (
      <div role="alert" className="flex items-center gap-3 text-sm">
        暂时无法核实账号权限，请稍后重试。
        <Button
          variant="outline"
          disabled={session.isFetching}
          onClick={() => session.refetch()}
        >
          重试
        </Button>
      </div>
    )
  }
  if (!session.data) return <p role="status">正在核实账号权限…</p>
  if (session.data.role !== "admin") return <Navigate to="/" replace />
  return (
    <History
      key={session.data.id}
      userId={session.data.id}
      checking={session.isFetching}
    />
  )
}

const selectStyle =
  "h-9 min-w-0 rounded-md border border-input bg-card px-3 text-sm shadow-xs focus-visible:ring-2 focus-visible:ring-ring"

function CodeSelect<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: Record<T, string>
  value?: T | null
  onChange: (value?: T) => void
}) {
  return (
    <label className="grid min-w-0 gap-2">
      {label}
      <select
        aria-label={label}
        className={selectStyle}
        value={value ?? ""}
        onChange={(event) =>
          onChange((event.target.value || undefined) as T | undefined)
        }
      >
        <option value="">全部{label}</option>
        {(Object.keys(options) as T[]).map((code) => (
          <option value={code} key={code}>
            {options[code]} · {code}
          </option>
        ))}
      </select>
    </label>
  )
}

function History({ userId, checking }: { userId: string; checking: boolean }) {
  const [draft, setDraft] = useState<AuditFilters>({})
  const [filters, setFilters] = useState<AuditFilters>({})
  const [page, setPage] = useState(1)
  const [limit, setLimit] = useState(20)
  const query = { ...filters, skip: (page - 1) * limit, limit }
  const logs = useQuery({
    queryKey: ["audit-logs", userId, "list", query],
    queryFn: async ({ signal }) =>
      (await AuditLogsService.readAuditLogs({ query, signal })).data,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
  })

  // Keep the failed list request mounted through a /me check. Never retry a 403 in a loop.
  if (checking) return <p role="status">正在核实账号权限…</p>

  const dirty = hashKey([draft]) !== hashKey([filters])
  const invalidRange =
    draft.start_date && draft.end_date && draft.start_date > draft.end_date
  function apply(values: AuditFilters) {
    const next = {
      ...values,
      actor_email: values.actor_email?.trim() || undefined,
      keyword: values.keyword?.trim() || undefined,
    }
    setPage(1)
    setDraft(next)
    setFilters(next)
    if (page === 1 && hashKey([next]) === hashKey([filters])) logs.refetch()
  }

  return (
    <div className="space-y-6 dark:scheme-dark" lang="zh-CN">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">审计日志</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            全站操作与安全事件，按 UTC 时间倒序排列。
          </p>
        </div>
        <ExportCsv
          userId={userId}
          filters={filters}
          disabled={dirty || !logs.isSuccess}
        />
      </div>
      <form
        aria-label="筛选审计日志"
        autoComplete="off"
        className="space-y-4 rounded-xl border bg-card p-5 text-sm"
        onSubmit={(event) => {
          event.preventDefault()
          if (!invalidRange) apply(draft)
        }}
      >
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          <CodeSelect
            label="动作"
            options={actions}
            value={draft.action}
            onChange={(action) => setDraft({ ...draft, action })}
          />
          <CodeSelect
            label="资源类型"
            options={resources}
            value={draft.resource_type}
            onChange={(resource_type) => setDraft({ ...draft, resource_type })}
          />
          <label htmlFor="audit-email" className="grid gap-2">
            操作者邮箱
            <Input
              id="audit-email"
              placeholder="输入完整邮箱地址"
              maxLength={255}
              value={draft.actor_email ?? ""}
              onChange={(e) =>
                setDraft({ ...draft, actor_email: e.target.value || undefined })
              }
            />
          </label>
          <label htmlFor="audit-start" className="grid gap-2">
            开始日期（UTC）
            <Input
              id="audit-start"
              type="date"
              min="0001-01-01"
              max="9999-12-31"
              value={draft.start_date ?? ""}
              onChange={(e) =>
                setDraft({ ...draft, start_date: e.target.value || undefined })
              }
            />
          </label>
          <label htmlFor="audit-end" className="grid gap-2">
            结束日期（UTC）
            <Input
              id="audit-end"
              type="date"
              min="0001-01-01"
              max="9999-12-30"
              value={draft.end_date ?? ""}
              onChange={(e) =>
                setDraft({ ...draft, end_date: e.target.value || undefined })
              }
            />
          </label>
          <label htmlFor="audit-keyword" className="grid gap-2">
            关键词
            <Input
              id="audit-keyword"
              placeholder="摘要或资源 ID"
              maxLength={100}
              value={draft.keyword ?? ""}
              onChange={(e) =>
                setDraft({ ...draft, keyword: e.target.value || undefined })
              }
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          {invalidRange ? (
            <p role="alert" className="mr-auto text-destructive">
              开始日期不能晚于结束日期
            </p>
          ) : (
            dirty && (
              <p role="status" className="mr-auto text-muted-foreground">
                筛选条件已修改，请先查询或重置后再导出。
              </p>
            )
          )}
          <Button type="button" variant="outline" onClick={() => apply({})}>
            <RotateCcw />
            重置
          </Button>
          <Button
            type="submit"
            disabled={!!invalidRange || (logs.isFetching && !dirty)}
          >
            <Search />
            查询
          </Button>
        </div>
      </form>
      <QueryState
        query={logs}
        empty={logs.data?.count === 0 ? "暂无符合条件的审计日志" : undefined}
      >
        <AuditTable rows={logs.data?.data ?? []} />
        <div className="flex flex-wrap items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-muted-foreground">
            每页
            <select
              aria-label="每页条数"
              className={selectStyle}
              value={limit}
              onChange={(event) => {
                setPage(1)
                setLimit(Number(event.target.value))
              }}
            >
              {[20, 50, 100].map((size) => (
                <option key={size} value={size}>
                  {size} 条
                </option>
              ))}
            </select>
          </label>
          <div className="min-w-52 flex-1">
            <Pagination
              label="审计日志分页"
              count={logs.data?.count ?? 0}
              page={page}
              pageSize={limit}
              onChange={setPage}
            />
          </div>
        </div>
      </QueryState>
    </div>
  )
}
