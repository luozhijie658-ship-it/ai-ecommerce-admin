import { useMutation, useQueryClient } from "@tanstack/react-query"
import { type FormEvent, useState } from "react"
import { toast } from "sonner"
import {
  SelectionService,
  type app__api__routes__selection__TaskCreate as TaskCreate,
  type TaskPublic,
  type TaskUpdate,
} from "@/client"
import { automationError, providers } from "@/components/Automation/common"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

interface TaskFormProps {
  task?: TaskPublic
  onClose: () => void
  onSaved: () => void
}

export function TaskForm({ task, onClose, onSaved }: TaskFormProps) {
  const client = useQueryClient()
  const [provider, setProvider] = useState<TaskPublic["provider"]>(
    task?.provider ?? "mock",
  )
  const [enabled, setEnabled] = useState(task?.enabled ?? true)
  const save = useMutation({
    mutationFn: async (body: TaskCreate) => {
      if (!task) {
        await SelectionService.createTask({ body })
        return
      }
      // Do not overwrite fields another administrator could have changed.
      const changes: TaskUpdate = { ...body }
      for (const key of Object.keys(body) as (keyof TaskCreate)[]) {
        if (body[key] === task[key]) delete changes[key]
      }
      if (Object.keys(changes).length)
        await SelectionService.updateTask({
          path: { task_id: task.id },
          body: changes,
        })
    },
    onSuccess: () => {
      toast.success(task ? "任务已保存" : "已新建选品任务")
      client.invalidateQueries({ queryKey: ["selection", "tasks"] })
      onSaved()
    },
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (save.isPending) return
    const values = new FormData(event.currentTarget)
    const interval = values.get("interval_minutes")
    save.mutate({
      name: String(values.get("name")).trim(),
      category: String(values.get("category")).trim() || null,
      provider,
      enabled,
      fetch_limit: Number(values.get("fetch_limit")),
      interval_minutes: interval ? Number(interval) : null,
    })
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{task ? "编辑任务" : "新建任务"}</DialogTitle>
          <DialogDescription>
            模拟数据源使用固定样本，真实数据源需由服务端配置。
          </DialogDescription>
        </DialogHeader>
        <form className="space-y-5" onSubmit={submit}>
          <div className="grid gap-2">
            <Label htmlFor="task-name">任务名称</Label>
            <Input
              id="task-name"
              name="name"
              required
              maxLength={100}
              pattern=".*\S.*"
              title="请输入非空白的任务名称"
              defaultValue={task?.name}
              placeholder="例如，杯具热销榜"
            />
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div className="grid gap-2">
              <Label htmlFor="task-provider">数据源</Label>
              <Select
                value={provider}
                onValueChange={(value) =>
                  setProvider(value as TaskPublic["provider"])
                }
              >
                <SelectTrigger className="w-full" id="task-provider">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {Object.entries(providers).map(([key, label]) => (
                    <SelectItem key={key} value={key}>
                      {label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="task-category">类目</Label>
              <Input
                id="task-category"
                name="category"
                maxLength={100}
                placeholder="全部类目"
                defaultValue={task?.category ?? ""}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="task-limit">抓取上限</Label>
              <Input
                type="number"
                id="task-limit"
                name="fetch_limit"
                required
                min={1}
                max={100}
                step={1}
                defaultValue={task?.fetch_limit ?? 20}
              />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="task-interval">执行间隔（分钟）</Label>
              <Input
                type="number"
                id="task-interval"
                name="interval_minutes"
                min={1}
                max={10080}
                step={1}
                defaultValue={task?.interval_minutes ?? ""}
                placeholder="仅手动"
              />
            </div>
          </div>
          <p className="text-xs text-muted-foreground">
            每次抓取 1–100 条。执行间隔为 1–10080 分钟，留空仅手动执行。
          </p>
          <Label>
            <Checkbox
              checked={enabled}
              onCheckedChange={(checked) => setEnabled(checked === true)}
            />
            启用任务
          </Label>
          {save.isError && (
            <p role="alert" className="text-sm text-destructive">
              {automationError(save.error)}
            </p>
          )}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={save.isPending}
              onClick={onClose}
            >
              取消
            </Button>
            <LoadingButton type="submit" loading={save.isPending}>
              保存
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
