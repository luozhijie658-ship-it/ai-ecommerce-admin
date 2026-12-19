import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Plus } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import {
  ComparisonService,
  type TargetCreate,
  type TargetPublic,
} from "@/client"
import { platforms, showError, time } from "@/components/Automation/common"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { Badge } from "@/components/ui/badge"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

interface TargetsProps {
  productId: string
  admin: boolean
  busy: boolean
}

const pageSize = 10

export function Targets({ productId, admin, busy }: TargetsProps) {
  const client = useQueryClient()
  const [platform, setPlatform] = useState<TargetCreate["platform"]>("taobao")
  const [sku, setSku] = useState("")
  const [page, setPage] = useState(1)
  const path = { product_id: productId }
  const query = { skip: (page - 1) * pageSize, limit: pageSize }
  const targets = useQuery({
    queryKey: ["comparison", productId, "targets", query],
    queryFn: async ({ signal }) =>
      (await ComparisonService.listTargets({ path, query, signal })).data,
  })
  const save = useMutation({
    mutationFn: (target: TargetCreate | TargetPublic) =>
      "id" in target
        ? ComparisonService.updateTarget({
            path: { ...path, target_id: target.id },
            body: { enabled: !target.enabled },
          })
        : ComparisonService.createTarget({ path, body: target }),
    onSuccess: ({ data }, target) => {
      if ("id" in target) {
        toast.success(
          data.enabled ? "已启用比价目标" : "已停用比价目标，历史记录保留",
        )
      } else {
        setSku("")
        setPage(1)
        toast.success("已添加比价目标，刷新比价后可查看报价")
      }
    },
    onError: showError,
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["comparison", productId] }),
  })
  const disabled = busy || save.isPending
  const saving = save.isPending ? save.variables : undefined
  return (
    <div className="space-y-4">
      {admin && (
        <form
          aria-label="添加比价目标"
          className="space-y-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (disabled || !sku.trim()) return
            save.mutate({ platform, external_sku: sku.trim() })
          }}
        >
          <p className="text-sm text-muted-foreground">
            {busy
              ? "正在刷新比价，完成后可调整目标。"
              : "请确认竞品与我方商品的款式、规格一致。更换 SKU 时，先停用旧目标再添加。"}
          </p>
          <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-2 sm:flex">
            <Select
              disabled={disabled}
              value={platform}
              onValueChange={(value) =>
                setPlatform(value as TargetCreate["platform"])
              }
            >
              <SelectTrigger aria-label="竞品平台" className="w-28">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {Object.entries(platforms).map(([code, label]) => (
                  <SelectItem key={code} value={code}>
                    {label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Input
              aria-label="竞品 SKU"
              placeholder="竞品 SKU"
              disabled={disabled}
              maxLength={128}
              required
              value={sku}
              onChange={(event) => setSku(event.target.value)}
            />
            <LoadingButton
              type="submit"
              className="col-span-2"
              disabled={disabled || !sku.trim()}
              loading={saving && !("id" in saving)}
            >
              <Plus />
              添加目标
            </LoadingButton>
          </div>
        </form>
      )}
      <QueryState
        query={targets}
        empty={targets.data?.count === 0 ? "暂无比价目标" : undefined}
      >
        <Table aria-label="比价目标列表">
          <TableHeader className="max-sm:sr-only">
            <TableRow>
              <TableHead>平台 / SKU</TableHead>
              <TableHead>更新时间</TableHead>
              <TableHead>状态</TableHead>
              {admin && <TableHead className="text-right">操作</TableHead>}
            </TableRow>
          </TableHeader>
          <TableBody>
            {targets.data?.data.map((target) => (
              <TableRow
                key={target.id}
                className="max-sm:grid max-sm:grid-cols-[minmax(0,1fr)_auto] max-sm:items-center max-sm:gap-2 max-sm:p-3 max-sm:[&>td]:p-0"
              >
                <TableCell className="min-w-0">
                  {platforms[target.platform]}
                  <p className="whitespace-normal break-all text-xs text-muted-foreground">
                    {target.external_sku}
                  </p>
                </TableCell>
                <TableCell className="text-xs text-muted-foreground max-sm:row-start-2">
                  <time dateTime={target.updated_at}>
                    {time(target.updated_at)}
                  </time>
                </TableCell>
                <TableCell className="max-sm:text-right">
                  <Badge variant={target.enabled ? "default" : "secondary"}>
                    {target.enabled ? "已启用" : "已停用"}
                  </Badge>
                </TableCell>
                {admin && (
                  <TableCell className="text-right">
                    <LoadingButton
                      variant="outline"
                      size="sm"
                      disabled={disabled}
                      loading={
                        saving && "id" in saving && saving.id === target.id
                      }
                      onClick={() => save.mutate(target)}
                    >
                      {target.enabled ? "停用" : "启用"}
                    </LoadingButton>
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Pagination
          label="比价目标分页"
          page={page}
          pageSize={pageSize}
          count={targets.data?.count ?? 0}
          onChange={setPage}
        />
      </QueryState>
    </div>
  )
}
