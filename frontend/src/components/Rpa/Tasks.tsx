import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { Download, RefreshCw, RotateCcw } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { RpaService, type app__rpa__Summary as Summary } from "@/client"
import { showError, time } from "@/components/Automation/common"
import { dateRange } from "@/components/Automation/dateRange"
import { FilterSelect } from "@/components/Automation/FilterSelect"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { active, downloadReport, providers, scenarios, statuses } from "./rpa"
import { Result, Status, TaskDetails } from "./TaskDetails"

type Filters = Partial<Pick<Summary, "scenario" | "provider" | "status">> & {
  start?: string
  end?: string
}
const limit = 10

export function Tasks() {
  const client = useQueryClient()
  const [page, setPage] = useState(1)
  const [filters, setFilters] = useState<Filters>({})
  const [detail, setDetail] = useState<string>()
  const { scenario, provider, status, start, end } = filters
  const { from, to, invalid } = dateRange(start, end)
  function apply(values: Filters) {
    setFilters(values)
    setPage(1)
  }
  const query = {
    scenario,
    provider,
    status,
    from,
    to,
    skip: (page - 1) * limit,
    limit,
  }
  const tasks = useQuery({
    queryKey: ["rpa", "tasks", query],
    queryFn: async ({ signal }) =>
      (await RpaService.readTasks({ query, signal })).data,
    enabled: !invalid,
    refetchInterval: ({ state }) =>
      !state.error && state.data?.data.some(active) ? 1500 : false,
  })
  const retry = useMutation({
    mutationFn: (task: Summary) =>
      RpaService.retryTask({
        path: { task_id: task.id },
        body: { failed_attempt_no: task.attempt_no },
      }),
    onSuccess: ({ data }) => {
      toast.success(`第 ${data.attempt_no} 次执行已排队`)
      if (status === "failed") {
        // Follow the new attempt even after it leaves this filtered page.
        setDetail(data.task_id)
      }
    },
    onError: showError,
    onSettled: () => client.invalidateQueries({ queryKey: ["rpa"] }),
  })
  const download = useMutation({
    mutationFn: downloadReport,
    onError: (error) => {
      if (
        isAxiosError(error) &&
        [404, 422].includes(error.response?.status ?? 0)
      ) {
        toast.error("报表文件不存在或不可用，请重新导出。")
      } else showError(error)
    },
  })
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <FilterSelect
          label="任务类型"
          all="全部类型"
          options={scenarios}
          value={scenario}
          onChange={(scenario) => apply({ ...filters, scenario })}
        />
        <FilterSelect
          label="执行方式"
          all="全部方式"
          options={providers}
          value={provider}
          onChange={(provider) => apply({ ...filters, provider })}
        />
        <FilterSelect
          label="任务状态"
          all="全部状态"
          options={statuses}
          value={status}
          onChange={(status) => apply({ ...filters, status })}
        />
        <Input
          type="date"
          className="w-auto"
          aria-label="创建开始日期"
          value={start ?? ""}
          max={end || "9999-12-30"}
          onChange={(event) => apply({ ...filters, start: event.target.value })}
        />
        <span className="text-sm text-muted-foreground">至</span>
        <Input
          type="date"
          className="w-auto"
          aria-label="创建结束日期"
          value={end ?? ""}
          min={start}
          max="9999-12-30"
          onChange={(event) => apply({ ...filters, end: event.target.value })}
        />
        <Button variant="outline" onClick={() => apply({})}>
          重置
        </Button>
        <Button
          className="ml-auto"
          variant="outline"
          disabled={!!invalid || tasks.isFetching}
          onClick={() => tasks.refetch()}
        >
          <RefreshCw />
          刷新任务
        </Button>
      </div>
      {invalid ? (
        <p role="alert" className="text-sm text-destructive">
          请检查任务创建日期范围。
        </p>
      ) : (
        <QueryState
          query={tasks}
          empty={
            tasks.data?.count === 0 ? "暂无符合条件的 RPA 任务" : undefined
          }
        >
          <Table aria-label="RPA 任务">
            <TableHeader className="max-xl:sr-only">
              <TableRow>
                <TableHead>任务类型 / 创建时间</TableHead>
                <TableHead>执行方式</TableHead>
                <TableHead>任务状态</TableHead>
                <TableHead>执行结果</TableHead>
                <TableHead className="text-right">操作</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {tasks.data?.data.map((task) => (
                <TableRow
                  key={task.id}
                  className="max-xl:grid max-xl:grid-cols-[1fr_auto] max-xl:items-center max-xl:gap-3 max-xl:p-4 max-xl:[&>td]:p-0"
                >
                  <TableCell className="min-w-0 xl:max-w-56">
                    <p className="font-medium">{scenarios[task.scenario]}</p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {time(task.created_at)}
                    </p>
                    <p
                      className="mt-1 truncate font-mono text-xs text-muted-foreground"
                      title={task.id}
                    >
                      {task.id}
                    </p>
                  </TableCell>
                  <TableCell className="max-xl:text-right">
                    {providers[task.provider]}
                  </TableCell>
                  <TableCell>
                    <Status status={task.status} />
                    <span className="ml-2 text-xs text-muted-foreground xl:mt-1 xl:ml-0 xl:block">
                      第 {task.attempt_no} 次
                    </span>
                  </TableCell>
                  <TableCell className="max-xl:col-span-2 xl:max-w-56">
                    <Result task={task} />
                  </TableCell>
                  <TableCell className="max-xl:col-start-2 max-xl:row-start-2">
                    <div className="flex flex-wrap justify-end gap-1">
                      <Button
                        variant="ghost"
                        size="sm"
                        onClick={() => setDetail(task.id)}
                      >
                        执行日志
                      </Button>
                      {task.status === "failed" &&
                        (task.attempt_no > task.max_retries ? (
                          <span className="self-center text-xs text-muted-foreground">
                            已达重试上限
                          </span>
                        ) : (
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={
                              retry.isPending ||
                              (!!task.lease_until &&
                                Date.parse(task.lease_until) > Date.now())
                            }
                            onClick={() => retry.mutate(task)}
                          >
                            <RotateCcw />
                            重试
                          </Button>
                        ))}
                      {task.scenario === "report_export" &&
                        task.status === "succeeded" && (
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={download.isPending}
                            onClick={() => download.mutate(task.id)}
                          >
                            <Download />
                            下载报表
                          </Button>
                        )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <Pagination
            label="RPA 任务分页"
            page={page}
            pageSize={limit}
            count={tasks.data?.count ?? 0}
            onChange={setPage}
          />
        </QueryState>
      )}
      {detail && (
        <TaskDetails id={detail} onClose={() => setDetail(undefined)} />
      )}
    </div>
  )
}
