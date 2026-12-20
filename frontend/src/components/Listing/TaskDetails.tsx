import { useQuery } from "@tanstack/react-query"
import { ExternalLink } from "lucide-react"
import { useState } from "react"
import {
  type ListingAttemptPublic,
  ListingService,
  type ListingTaskPublic,
} from "@/client"
import { platforms, providers, time } from "@/components/Automation/common"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { Badge } from "@/components/ui/badge"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { active, statuses } from "./listing"

export function Status({ attempt }: { attempt: ListingAttemptPublic }) {
  const { status } = attempt
  return (
    <Badge
      variant={
        status === "failed"
          ? "destructive"
          : status === "succeeded"
            ? "default"
            : "secondary"
      }
    >
      {statuses[status]}
    </Badge>
  )
}

function Failure({ attempt }: { attempt: ListingAttemptPublic }) {
  return (
    <div className="space-y-1 break-all whitespace-normal text-sm">
      <p>{attempt.error_message}</p>
      <p className="font-mono text-xs text-muted-foreground">
        {attempt.error_code}
      </p>
      {attempt.outcome_unknown && (
        <p className="text-amber-800 dark:text-amber-300">
          结果待确认，重试将先核对平台结果。
        </p>
      )}
    </div>
  )
}

export function Result({ task }: { task: ListingTaskPublic }) {
  if (task.status === "failed") return <Failure attempt={task} />
  if (task.status !== "succeeded")
    return <span className="text-muted-foreground">等待平台结果</span>
  return (
    <div className="space-y-1 break-all whitespace-normal">
      <p className="text-xs">{task.external_product_id}</p>
      {task.external_url && /^https?:\/\//i.test(task.external_url) && (
        <a
          className="inline-flex items-center gap-1 text-sm font-medium text-primary hover:underline"
          href={task.external_url}
          target="_blank"
          rel="noopener noreferrer"
        >
          {task.provider === "mock" ? "模拟商品链接" : "平台商品链接"}
          <ExternalLink className="size-3.5" />
        </a>
      )}
    </div>
  )
}

function Attempts({ task }: { task: ListingTaskPublic }) {
  const [page, setPage] = useState(1)
  const limit = 10
  const query = { skip: (page - 1) * limit, limit }
  const logs = useQuery({
    queryKey: [
      "listing",
      "attempts",
      task.id,
      task.attempt_no,
      task.status,
      query,
    ],
    queryFn: async ({ signal }) =>
      (
        await ListingService.readAttempts({
          path: { task_id: task.id },
          query,
          signal,
        })
      ).data,
  })
  return (
    <QueryState
      query={logs}
      empty={logs.data?.count === 0 ? "暂无执行日志" : undefined}
    >
      <ol className="divide-y rounded-md border">
        {logs.data?.data.map((item) => (
          <li key={item.attempt_no} className="space-y-2 p-3">
            <div className="flex items-center gap-2 font-medium">
              第 {item.attempt_no} 次执行 <Status attempt={item} />
            </div>
            <div className="space-y-1 break-all text-xs text-muted-foreground">
              <p>执行人　{item.requested_by ?? "—"}</p>
              <div className="flex flex-wrap gap-x-5 gap-y-1 tabular-nums">
                <span>排队 {time(item.queued_at)}</span>
                <span>开始 {time(item.started_at)}</span>
                <span>结束 {time(item.finished_at)}</span>
              </div>
            </div>
            {item.status === "failed" && <Failure attempt={item} />}
          </li>
        ))}
      </ol>
      <Pagination
        label="执行日志分页"
        page={page}
        pageSize={limit}
        count={logs.data?.count ?? 0}
        onChange={setPage}
      />
    </QueryState>
  )
}

export function TaskDetails({
  id,
  onClose,
}: {
  id: string
  onClose: () => void
}) {
  const detail = useQuery({
    queryKey: ["listing", "task", id],
    queryFn: async ({ signal }) =>
      (await ListingService.readTask({ path: { task_id: id }, signal })).data,
    refetchInterval: ({ state }) =>
      !state.error && state.data && active(state.data) ? 1500 : false,
  })
  const task = detail.data
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto text-sm sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>执行日志</DialogTitle>
          <DialogDescription className="break-all">
            任务 ID　{id}
          </DialogDescription>
        </DialogHeader>
        <QueryState query={detail}>
          {task && (
            <>
              <div className="space-y-2 break-all">
                <p className="flex items-center gap-2 font-medium">
                  {platforms[task.platform]} · {providers[task.provider]}上架{" "}
                  <Status attempt={task} />
                </p>
                <p>批次 ID　{task.batch_id}</p>
                <p>
                  商品 ID　{task.product_ref} · 审批版本 {task.approved_version}
                  {!task.product_id && "（已删除）"}
                </p>
                <p>
                  提交人　{task.requested_by ?? "—"} · {time(task.created_at)}
                </p>
                {task.status === "succeeded" && <Result task={task} />}
              </div>
              <Attempts task={task} />
            </>
          )}
        </QueryState>
      </DialogContent>
    </Dialog>
  )
}
