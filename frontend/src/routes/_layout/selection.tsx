import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { useCallback, useState } from "react"
import { SelectionService, type TaskPublic } from "@/client"
import { showError } from "@/components/Automation/common"
import { Candidates } from "@/components/Selection/Candidates"
import { RunProgress, Runs } from "@/components/Selection/Runs"
import { Tasks } from "@/components/Selection/Tasks"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"
import { BRAND_NAME } from "@/lib/brand"

export const Route = createFileRoute("/_layout/selection")({
  component: Selection,
  head: () => ({ meta: [{ title: `自动选品 · ${BRAND_NAME}` }] }),
})

const pageSize = 20

function Selection() {
  const { user } = useAuth()
  const admin = user?.role === "admin"
  const client = useQueryClient()
  const [tab, setTab] = useState("tasks")
  const [page, setPage] = useState(1)
  const [logTask, setLogTask] = useState<TaskPublic>()
  const [firstRun, setFirstRun] = useState<string>()
  const [active, setActive] = useState<
    Record<string, { id: string; name: string }>
  >({})

  const query = { skip: (page - 1) * pageSize, limit: pageSize }
  const tasks = useQuery({
    queryKey: ["selection", "tasks", query],
    queryFn: async ({ signal }) =>
      (await SelectionService.readTasks({ query, signal })).data,
  })

  const submit = useMutation({
    mutationFn: (task: TaskPublic) =>
      SelectionService.submitRun({ path: { task_id: task.id } }),
    onSuccess: ({ data }, task) => {
      setActive((previous) => ({
        ...previous,
        [task.id]: { id: data.run_id, name: task.name },
      }))
      client.invalidateQueries({ queryKey: ["selection", "runs"] })
    },
    onError: (error) => {
      showError(error)
      client.invalidateQueries({ queryKey: ["selection", "tasks"] })
    },
  })

  const finished = useCallback(
    (taskId: string) => {
      setActive((previous) => {
        const next = { ...previous }
        delete next[taskId]
        return next
      })
      client.invalidateQueries({ queryKey: ["selection", "runs"] })
      client.invalidateQueries({ queryKey: ["selection", "candidates"] })
    },
    [client],
  )

  return (
    <div className="space-y-6" lang="zh-CN">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">自动选品</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          执行选品任务，查看去重结果，将候选商品导入商品库待审核。
        </p>
      </div>
      {Object.entries(active).map(([taskId, run]) => (
        <RunProgress
          key={run.id}
          taskId={taskId}
          runId={run.id}
          name={run.name}
          onDone={finished}
        />
      ))}
      <Tabs
        value={tab}
        onValueChange={(next) => {
          setTab(next)
          setLogTask(undefined)
          setFirstRun(undefined)
        }}
        className="gap-5"
      >
        <TabsList aria-label="自动选品">
          <TabsTrigger value="tasks">选品任务</TabsTrigger>
          <TabsTrigger value="runs">执行日志</TabsTrigger>
          <TabsTrigger value="candidates">候选商品</TabsTrigger>
        </TabsList>
        <TabsContent value="tasks">
          <Tasks
            admin={admin}
            tasks={tasks}
            page={page}
            pageSize={pageSize}
            onPage={setPage}
            onRun={submit.mutate}
            isBusy={(id) => Boolean(active[id]) || submit.isPending}
            onLogs={(task) => {
              setLogTask(task)
              setTab("runs")
            }}
          />
        </TabsContent>
        <TabsContent value="runs">
          <Runs
            tasks={tasks.data?.data ?? []}
            task={logTask}
            onClearTask={() => setLogTask(undefined)}
            onCandidates={(runId) => {
              setFirstRun(runId)
              setTab("candidates")
            }}
          />
        </TabsContent>
        <TabsContent value="candidates">
          <Candidates
            admin={admin}
            firstRun={firstRun}
            onClearRun={() => setFirstRun(undefined)}
          />
        </TabsContent>
      </Tabs>
    </div>
  )
}
