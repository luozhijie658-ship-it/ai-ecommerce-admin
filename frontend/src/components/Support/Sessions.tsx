import { useMutation } from "@tanstack/react-query"
import { MessageSquareText, Plus } from "lucide-react"
import { useState } from "react"
import { type SessionPublic, SupportService } from "@/client"
import { automationError, time } from "@/components/Automation/common"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import { cn } from "@/lib/utils"

export function NewSession({
  onCreated,
  disabled,
}: {
  onCreated: (session: SessionPublic) => void
  disabled: boolean
}) {
  const [open, setOpen] = useState(false)
  const [title, setTitle] = useState("")
  const create = useMutation({
    mutationFn: () =>
      SupportService.createSession({ body: { title: title.trim() } }),
    onSuccess: ({ data }) => {
      setOpen(false)
      onCreated(data)
    },
  })
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (create.isPending) return
        create.reset()
        setTitle("")
        setOpen(next)
      }}
    >
      <DialogTrigger asChild>
        <Button disabled={disabled}>
          <Plus />
          新建会话
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>新建会话</DialogTitle>
          <DialogDescription>
            为本次咨询填写标题，方便稍后查找。
          </DialogDescription>
        </DialogHeader>
        <form
          className="grid gap-4"
          onSubmit={(event) => {
            event.preventDefault()
            if (title.trim() && !create.isPending) create.mutate()
          }}
        >
          <label htmlFor="session-title" className="grid gap-2 text-sm">
            会话标题
            <Input
              id="session-title"
              maxLength={100}
              required
              value={title}
              disabled={create.isPending}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="请输入会话标题"
            />
          </label>
          {create.isError && (
            <p role="alert" className="text-sm text-destructive">
              {automationError(create.error)}
            </p>
          )}
          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              disabled={create.isPending}
              onClick={() => setOpen(false)}
            >
              取消
            </Button>
            <LoadingButton
              type="submit"
              disabled={!title.trim()}
              loading={create.isPending}
            >
              创建
            </LoadingButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}

export function Sessions({
  sessions,
  activeId,
  onSelect,
  disabled,
}: {
  sessions: SessionPublic[]
  activeId?: string
  onSelect: (session: SessionPublic) => void
  disabled: boolean
}) {
  return (
    <ul className="flex min-h-0 gap-1 overflow-x-auto px-1 py-1 lg:flex-1 lg:flex-col lg:overflow-y-auto">
      {sessions.map((session) => (
        <li key={session.id} className="w-48 shrink-0 lg:w-full">
          <button
            type="button"
            aria-pressed={activeId === session.id}
            title={session.title}
            onClick={() => onSelect(session)}
            disabled={disabled}
            className={cn(
              "flex w-full cursor-pointer items-start gap-2 rounded-lg border border-transparent p-3 text-left text-sm transition-colors disabled:cursor-wait",
              activeId === session.id
                ? "border-primary/25 bg-primary/10"
                : "hover:bg-accent",
            )}
          >
            <MessageSquareText className="mt-0.5 size-4 shrink-0 text-primary" />
            <span className="min-w-0">
              <span className="block truncate font-medium">
                {session.title}
              </span>
              <span className="mt-1 block text-xs text-muted-foreground">
                {session.last_turn} 轮 · {time(session.updated_at)}
              </span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  )
}
