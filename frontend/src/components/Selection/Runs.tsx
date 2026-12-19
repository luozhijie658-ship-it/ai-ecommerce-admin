import { useQuery } from "@tanstack/react-query"
import { LoaderCircle, RefreshCw } from "lucide-react"
import { useEffect, useState } from "react"
import { toast } from "sonner"
import {
  type SelectionRunPublic,
  SelectionService,
  type TaskPublic,
} from "@/client"
import {
  automationError,
  providers,
  time,
} from "@/components/Automation/common"
import { FilterSelect } from "@/components/Automation/FilterSelect"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

const statuses = {
  queued: "排队中",
  running: "执行中",
  succeeded: "成功",
  failed: "失败",
}
const triggers = { manual: "手动", scheduled: "定时" }
const pageSize = 20

function inProgress(run: SelectionRunPublic) {
  return run.status === "queued" || run.status === "running"
}

interface ProgressProps {
  taskId: string
  runId: string
  name: string
  onDone: (taskId: string) => void
}

export function RunProgress({ taskId, runId, name, onDone }: ProgressProps) {
  const run = useQuery({
    queryKey: ["selection", "run", runId],
    queryFn: async ({ signal }) =>
      (await SelectionService.readRun({ path: { run_id: runId }, signal }))
        .data,
    refetchInterval: ({ state }) =>
      state.data && inProgress(state.data) && !state.error ? 1500 : false,
  })
  const result = run.data
  useEffect(() => {
    if (!result || inProgress(result)) return
    if (result.status === "failed")
      toast.error(`${name} 执行失败，${result.error || "请查看执行日志"}`, {
        id: runId,
      })
    else
      toast.success(
        `${name} 执行成功，新增 ${result.inserted_count} 条，去重 ${result.duplicate_count} 条`,
        { id: runId },
      )
    onDone(taskId)
  }, [name, onDone, result, runId, taskId])

  return (
    <div
      role="status"
      className="flex flex-wrap items-center gap-2 rounded-md bg-muted px-4 py-3 text-sm"
    >
      <span className="truncate font-medium">{name}</span>
      {run.isError ? (
        <>
          <span className="text-destructive">
            无法查询执行进度。{automationError(run.error)}
          </span>
          <Button size="sm" variant="outline" onClick={() => run.refetch()}>
            重试
          </Button>
          <Button size="sm" variant="ghost" onClick={() => onDone(taskId)}>
            停止跟踪
          </Button>
        </>
      ) : (
        <>
          <LoaderCircle className="size-4 animate-spin" />
          {statuses[result?.status ?? "queued"]}
        </>
      )}
    </div>
  )
}

interface RunsProps {
  tasks: TaskPublic[]
  task?: TaskPublic
  onClearTask: () => void
  onCandidates: (runId: string) => void
}

export function Runs({ tasks, task, onClearTask, onCandidates }: RunsProps) {
  const [page, setPage] = useState(1)
  const [trigger, setTrigger] = useState<SelectionRunPublic["trigger"]>()
  const [status, setStatus] = useState<SelectionRunPublic["status"]>()
  const query = {
    skip: (page - 1) * pageSize,
    limit: pageSize,
    task_id: task?.id,
    trigger,
    status,
  }
  const logs = useQuery({
    queryKey: ["selection", "runs", query],
    queryFn: async ({ signal }) =>
      (await SelectionService.readRuns({ query, signal })).data,
    // Scheduled runs and jobs started in another session have no local tracker.
    refetchInterval: ({ state }) =>
      state.data?.data.some(inProgress) && !state.error ? 3000 : false,
  })
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        {task && (
          <Button
            size="sm"
            variant="secondary"
            title={task.name}
            onClick={() => {
              setPage(1)
              onClearTask()
            }}
          >
            <span className="max-w-44 truncate">{task.name}</span> ×
          </Button>
        )}
        <FilterSelect
          label="触发方式"
          all="全部触发方式"
          value={trigger}
          options={triggers}
          onChange={(value) => {
            setPage(1)
            setTrigger(value)
          }}
        />
        <FilterSelect
          label="执行状态"
          all="全部状态"
          value={status}
          options={statuses}
          onChange={(value) => {
            setPage(1)
            setStatus(value)
          }}
        />
        <Button
          className="ml-auto"
          variant="outline"
          disabled={logs.isFetching}
          onClick={() => logs.refetch()}
        >
          <RefreshCw />
          刷新日志
        </Button>
      </div>
      <QueryState
        query={logs}
        empty={logs.data?.count === 0 ? "暂无执行日志" : undefined}
      >
        <Table
          aria-label="执行日志"
          className="tabular-nums [&_td]:px-2 [&_th]:px-2"
        >
          <TableHeader>
            <TableRow>
              {[
                "任务 / 触发方式",
                "状态",
                "开始时间",
                "结束时间",
                "抓取",
                "新增",
                "去重",
                "无效",
                "失败原因",
                "操作",
              ].map((label) => (
                <TableHead key={label}>{label}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {logs.data?.data.map((run) => {
              const name =
                tasks.find((item) => item.id === run.task_id)?.name ??
                task?.name ??
                run.task_id
              return (
                <TableRow key={run.id}>
                  <TableCell>
                    <p className="max-w-44 truncate font-medium" title={name}>
                      {name}
                    </p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {triggers[run.trigger]} · {providers[run.provider]} ·{" "}
                      {run.fetch_limit} 条
                    </p>
                    <details className="mt-1 max-w-44 text-xs whitespace-normal break-all text-muted-foreground">
                      <summary className="cursor-pointer">执行详情</summary>
                      <p>批次 {run.id}</p>
                      <p>任务 {run.task_id}</p>
                      <p>类目 {run.category ?? "全部"}</p>
                      <p>提交于 {time(run.created_at)}</p>
                      {run.trigger === "scheduled" ? (
                        <p>计划于 {time(run.scheduled_for)}</p>
                      ) : (
                        <p>触发人 {run.requested_by ?? "—"}</p>
                      )}
                    </details>
                  </TableCell>
                  <TableCell>
                    <Badge
                      variant={
                        run.status === "failed"
                          ? "destructive"
                          : run.status === "succeeded"
                            ? "default"
                            : "secondary"
                      }
                    >
                      {statuses[run.status]}
                    </Badge>
                  </TableCell>
                  <TableCell className="w-24 whitespace-normal text-xs">
                    {time(run.started_at)}
                  </TableCell>
                  <TableCell className="w-24 whitespace-normal text-xs">
                    {time(run.finished_at)}
                  </TableCell>
                  <TableCell>{run.fetched_count}</TableCell>
                  <TableCell>{run.inserted_count}</TableCell>
                  <TableCell>{run.duplicate_count}</TableCell>
                  <TableCell>{run.invalid_count}</TableCell>
                  <TableCell className="min-w-24 max-w-48 whitespace-normal break-all text-xs">
                    {run.error ?? "—"}
                  </TableCell>
                  <TableCell>
                    {run.inserted_count > 0 ? (
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => onCandidates(run.id)}
                      >
                        查看候选
                      </Button>
                    ) : (
                      "—"
                    )}
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
        <Pagination
          label="日志分页"
          page={page}
          pageSize={pageSize}
          count={logs.data?.count ?? 0}
          onChange={setPage}
        />
      </QueryState>
    </div>
  )
}
