import { Copy } from "lucide-react"
import { toast } from "sonner"
import type { AuditLogPublic } from "@/client"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { actions, resources } from "./labels"

const roles = { admin: "管理员", operator: "运营" }

function actor(row: AuditLogPublic) {
  if (row.actor_email) return row.actor_email
  switch (row.detail_json.source) {
    case "anonymous":
      return "匿名访问"
    case "worker":
      return "后台任务"
    case "system":
      return "系统"
    case "rpa_client":
      return "影刀客户端"
    default:
      return "—"
  }
}

async function copyResource(id: string) {
  try {
    await navigator.clipboard.writeText(id)
    toast.success("已复制资源 ID")
  } catch {
    toast.error("复制失败，请手动选择资源 ID 复制")
  }
}

function Details({ row }: { row: AuditLogPublic }) {
  const resourceId = row.resource_id
  return (
    <Dialog>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm">
          详情
        </Button>
      </DialogTrigger>
      <DialogContent className="max-h-[calc(100dvh-2rem)] grid-cols-1 overflow-y-auto text-sm sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>审计日志详情</DialogTitle>
          <DialogDescription className="break-all">
            {row.summary}
          </DialogDescription>
        </DialogHeader>
        <dl className="grid grid-cols-[auto_1fr] items-baseline gap-x-4 gap-y-2 break-all [&_dt]:text-muted-foreground">
          <dt>日志 ID</dt>
          <dd>{row.id}</dd>
          <dt>时间（UTC）</dt>
          <dd>{row.created_at}</dd>
          <dt>操作者</dt>
          <dd>{actor(row)}</dd>
          <dt>操作者 ID</dt>
          <dd>{row.actor_id ?? "—"}</dd>
          <dt>角色</dt>
          <dd>{row.actor_role ? roles[row.actor_role] : "—"}</dd>
          <dt>IP 地址</dt>
          <dd>{row.ip_address ?? "—"}</dd>
          <dt>动作</dt>
          <dd>
            {actions[row.action]} · {row.action}
          </dd>
          <dt>资源类型</dt>
          <dd>
            {resources[row.resource_type]} · {row.resource_type}
          </dd>
          <dt>资源 ID</dt>
          <dd className="flex items-center gap-1">
            <span className="select-all">{resourceId ?? "—"}</span>
            {resourceId && (
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="复制资源 ID"
                onClick={() => copyResource(resourceId)}
              >
                <Copy />
              </Button>
            )}
          </dd>
        </dl>
        <section className="space-y-2">
          <h3 className="font-medium">事件详情</h3>
          <pre className="rounded-md bg-muted p-3 text-xs break-all whitespace-pre-wrap">
            {JSON.stringify(row.detail_json, null, 2)}
          </pre>
        </section>
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">关闭</Button>
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function AuditTable({ rows }: { rows: AuditLogPublic[] }) {
  return (
    <Table aria-label="审计日志列表">
      <TableHeader>
        <TableRow>
          <TableHead aria-sort="descending">时间（UTC）</TableHead>
          <TableHead>操作者 / 角色</TableHead>
          <TableHead>动作</TableHead>
          <TableHead>资源类型 / ID</TableHead>
          <TableHead>摘要</TableHead>
          <TableHead>IP 地址</TableHead>
          <TableHead className="text-right">操作</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map((row) => (
          <TableRow
            key={row.id}
            className="[&_p]:mt-1 [&_p]:text-xs [&_p]:text-muted-foreground"
          >
            <TableCell className="tabular-nums">
              {row.created_at.slice(0, 10)}
              <p>{row.created_at.slice(11, 19)}</p>
            </TableCell>
            <TableCell className="min-w-36 max-w-56 break-all whitespace-normal">
              {actor(row)}
              <p>{row.actor_role ? roles[row.actor_role] : "—"}</p>
            </TableCell>
            <TableCell>
              {actions[row.action]}
              <p>{row.action}</p>
            </TableCell>
            <TableCell>
              {resources[row.resource_type]}
              <p className="max-w-44 font-mono break-all whitespace-normal select-all">
                {row.resource_id ?? "—"}
              </p>
            </TableCell>
            <TableCell className="min-w-36 max-w-64 break-words whitespace-normal">
              {row.summary}
            </TableCell>
            <TableCell className="max-w-36 break-all whitespace-normal">
              {row.ip_address ?? "—"}
            </TableCell>
            <TableCell className="text-right">
              <Details row={row} />
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
}
