import { useQuery } from "@tanstack/react-query"
import { useState } from "react"
import {
  type Attempt,
  RpaService,
  type app__rpa__Summary as Summary,
  type TaskDetail,
} from "@/client"
import { platforms, time } from "@/components/Automation/common"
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
import { active, providers, scenarios, statuses } from "./rpa"

export function Status({ status }: Pick<Summary, "status">) {
  return (
    <Badge
      title={status}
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

export function Result({ task }: { task: Summary | Attempt }) {
  if (task.status === "failed")
    return (
      <div className="space-y-1 break-all whitespace-normal">
        <p className="text-destructive">{task.error_detail}</p>
        <p className="font-mono text-xs text-muted-foreground">
          {task.error_code}
        </p>
      </div>
    )
  if (task.status !== "succeeded")
    return <span className="text-muted-foreground">等待执行结果</span>

  const result = task.result
  const submitted =
    result?.submitted_count ??
    (Array.isArray(result?.products) ? result.products.length : null)
  return (
    <p>
      {typeof submitted === "number"
        ? `已提交 ${submitted} 件商品`
        : typeof result?.row_count === "number"
          ? `已导出 ${result.row_count} 行`
          : "执行完成"}
    </p>
  )
}

function TaskSummary({ task }: { task: TaskDetail }) {
  const { platform, products, format, filters } = task.payload
  const dates = filters && typeof filters === "object" ? filters : {}
  return (
    <div className="space-y-2 break-all">
      <p className="flex flex-wrap items-center gap-2 font-medium">
        {scenarios[task.scenario]} · {providers[task.provider]}
        <Status status={task.status} />
      </p>
      {task.scenario === "listing_form" && Array.isArray(products) && (
        <p>
          {typeof platform === "string" &&
            Object.keys(platforms).includes(platform) &&
            platforms[platform as keyof typeof platforms]}
          {" · "}
          {products.length} 件商品
          {" · "}
          {products.map((p) => p.name).join("、")}
        </p>
      )}
      {task.scenario === "report_export" && (
        <p>
          销售报表 · {format === "xlsx" ? "Excel（XLSX）" : "CSV"} · UTC{" "}
          {"from" in dates && typeof dates.from === "string"
            ? dates.from
            : "不限"}
          {" 至 "}
          {"to" in dates && typeof dates.to === "string" ? dates.to : "不限"}
        </p>
      )}
      <p className="text-muted-foreground">
        提交人　{task.requested_by ?? "—"} · {time(task.created_at)} · 最多重试{" "}
        {task.max_retries} 次
      </p>
    </div>
  )
}

function Attempts({ task }: { task: TaskDetail }) {
  const [page, setPage] = useState(1)
  const limit = 10
  const query = { limit, skip: (page - 1) * limit }
  const logs = useQuery({
    queryKey: ["rpa", "logs", task.id, task.attempt_no, task.status, query],
    queryFn: async ({ signal }) =>
      (
        await RpaService.readLogs({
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
        {logs.data?.data.map((log) => (
          <li key={log.id} className="space-y-2 break-all p-3">
            <div className="flex items-center gap-2 font-medium">
              第 {log.attempt_no} 次执行 <Status status={log.status} />
              {log.duration_ms != null && (
                <span className="ml-auto text-xs text-muted-foreground">
                  {log.duration_ms} ms
                </span>
              )}
            </div>
            <p className="text-xs text-muted-foreground">
              执行器　{log.executor_id ?? "—"}
              {log.device_id && ` · 设备 ${log.device_id}`}
            </p>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground tabular-nums">
              <span>派发 {time(log.dispatched_at)}</span>
              <span>开始 {time(log.started_at)}</span>
              <span>结束 {time(log.finished_at)}</span>
            </div>
            <Result task={log} />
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
    queryKey: ["rpa", "task", id],
    queryFn: async ({ signal }) =>
      (
        await RpaService.readTask({
          path: { task_id: id },
          signal,
        })
      ).data,
    refetchInterval: ({ state }) =>
      !state.error && state.data && active(state.data) ? 1500 : false,
  })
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
          {detail.data && (
            <>
              <TaskSummary task={detail.data} />
              <Attempts task={detail.data} />
            </>
          )}
        </QueryState>
      </DialogContent>
    </Dialog>
  )
}
