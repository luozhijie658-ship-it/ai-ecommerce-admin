import {
  type UseQueryResult,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query"
import { Play, Plus } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import {
  type SelectionPage_TaskPublic_,
  SelectionService,
  type TaskPublic,
} from "@/client"
import { providers, showError, time } from "@/components/Automation/common"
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
import { TaskForm } from "./TaskForm"

interface TasksProps {
  admin: boolean
  tasks: UseQueryResult<SelectionPage_TaskPublic_>
  page: number
  pageSize: number
  onPage: (page: number) => void
  onRun: (task: TaskPublic) => void
  isBusy: (id: string) => boolean
  onLogs: (task: TaskPublic) => void
}

export function Tasks({
  admin,
  tasks,
  page,
  pageSize,
  onPage,
  onRun,
  isBusy,
  onLogs,
}: TasksProps) {
  const client = useQueryClient()
  const [editing, setEditing] = useState<TaskPublic | "new">()
  const toggle = useMutation({
    mutationFn: (task: TaskPublic) =>
      SelectionService.updateTask({
        path: { task_id: task.id },
        body: { enabled: !task.enabled },
      }),
    onSuccess: ({ data }) => {
      toast.success(data.enabled ? "任务已启用" : "任务已停用")
    },
    onError: showError,
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["selection", "tasks"] }),
  })

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          手动执行不会改变下次定时执行时间。
        </p>
        {admin && (
          <Button onClick={() => setEditing("new")}>
            <Plus />
            新建任务
          </Button>
        )}
      </div>
      <QueryState
        query={tasks}
        empty={
          tasks.data?.count === 0
            ? admin
              ? "暂无选品任务，点击「新建任务」开始选品。"
              : "暂无选品任务，请联系管理员创建。"
            : undefined
        }
      >
        <Table aria-label="选品任务">
          <TableHeader className="max-xl:sr-only">
            <TableRow>
              <TableHead>任务 / 数据源</TableHead>
              <TableHead>类目 / 抓取上限</TableHead>
              <TableHead>执行计划</TableHead>
              <TableHead>状态</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {tasks.data?.data.map((task) => (
              <TableRow
                key={task.id}
                className="max-xl:grid max-xl:grid-cols-[minmax(0,1fr)_auto] max-xl:items-center max-xl:gap-y-3 max-xl:p-4 max-xl:[&>td]:p-0"
              >
                <TableCell className="min-w-0">
                  <p
                    className="truncate font-medium xl:max-w-40 2xl:max-w-64"
                    title={task.name}
                  >
                    {task.name}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {providers[task.provider]}数据源
                  </p>
                </TableCell>
                <TableCell className="max-xl:col-span-2">
                  <span
                    className="inline-block max-w-40 truncate align-bottom xl:max-w-28"
                    title={task.category ?? undefined}
                  >
                    {task.category || "全部类目"}
                  </span>
                  <span className="ml-2 text-muted-foreground">
                    最多 {task.fetch_limit} 条
                  </span>
                </TableCell>
                <TableCell className="max-xl:col-span-2">
                  {task.interval_minutes
                    ? `每 ${task.interval_minutes} 分钟`
                    : "仅手动"}
                  {task.next_run_at && (
                    <p className="mt-1 text-xs tabular-nums text-muted-foreground">
                      下次 {time(task.next_run_at)}
                    </p>
                  )}
                </TableCell>
                <TableCell className="max-xl:col-start-2 max-xl:row-start-1">
                  <Badge variant={task.enabled ? "default" : "secondary"}>
                    {task.enabled ? "已启用" : "已停用"}
                  </Badge>
                </TableCell>
                <TableCell className="max-xl:col-span-2">
                  <div className="flex flex-wrap justify-end gap-1">
                    {admin && (
                      <>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={toggle.isPending}
                          onClick={() => setEditing(task)}
                        >
                          编辑
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabled={toggle.isPending}
                          onClick={() => toggle.mutate(task)}
                        >
                          {task.enabled ? "停用" : "启用"}
                        </Button>
                      </>
                    )}
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => onLogs(task)}
                    >
                      查看日志
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={
                        !task.enabled || isBusy(task.id) || toggle.isPending
                      }
                      onClick={() => onRun(task)}
                    >
                      <Play />
                      手动执行
                    </Button>
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Pagination
          label="任务分页"
          page={page}
          pageSize={pageSize}
          count={tasks.data?.count ?? 0}
          onChange={onPage}
        />
      </QueryState>
      {admin && editing && (
        <TaskForm
          task={editing === "new" ? undefined : editing}
          onClose={() => setEditing(undefined)}
          onSaved={() => {
            if (editing === "new") onPage(1)
            setEditing(undefined)
          }}
        />
      )}
    </div>
  )
}
