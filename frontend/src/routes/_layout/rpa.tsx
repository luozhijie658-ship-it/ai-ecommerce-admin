import { createFileRoute } from "@tanstack/react-router"
import { useState } from "react"
import { TaskForm } from "@/components/Rpa/TaskForm"
import { Tasks } from "@/components/Rpa/Tasks"
import { Tokens } from "@/components/Rpa/Tokens"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"
import { BRAND_NAME } from "@/lib/brand"

export const Route = createFileRoute("/_layout/rpa")({
  component: Rpa,
  head: () => ({ meta: [{ title: `影刀 RPA · ${BRAND_NAME}` }] }),
})

function Rpa() {
  const { user } = useAuth()
  const admin = user?.role === "admin"
  const [tab, setTab] = useState("tasks")
  return (
    <div className="space-y-6" lang="zh-CN">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">影刀 RPA</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          提交自动填表上架或销售报表导出任务，查看执行进度和日志。
        </p>
      </div>
      <Tabs
        value={!admin && tab === "tokens" ? "tasks" : tab}
        onValueChange={setTab}
        className="gap-5"
      >
        <TabsList aria-label="影刀 RPA">
          <TabsTrigger value="tasks">任务列表</TabsTrigger>
          <TabsTrigger value="create">创建任务</TabsTrigger>
          {admin && <TabsTrigger value="tokens">令牌管理</TabsTrigger>}
        </TabsList>
        <TabsContent value="tasks">
          <Tasks />
        </TabsContent>
        <TabsContent value="create">
          <TaskForm onSubmitted={() => setTab("tasks")} />
        </TabsContent>
        {admin && (
          <TabsContent value="tokens">
            <Tokens />
          </TabsContent>
        )}
      </Tabs>
    </div>
  )
}
