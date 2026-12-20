import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Copy, KeyRound } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"

import { RpaService, type TokenInfo, type TokenRequest } from "@/client"
import { automationError, time } from "@/components/Automation/common"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { Badge } from "@/components/ui/badge"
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
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"

const scopes = ["pull", "callback"] as const
const labels = { pull: "拉取任务", callback: "提交回执" }
const limit = 10
type Action =
  | { mode: "创建"; token?: undefined }
  | { mode: "轮换" | "撤销"; token: TokenInfo }

function localDate(value?: string | null) {
  if (!value) return ""
  const date = new Date(value)
  date.setTime(date.getTime() - date.getTimezoneOffset() * 60_000)
  return date.toISOString().slice(0, 16)
}

function TokenDialog({
  action: { mode, token },
  onClose,
  refresh,
}: {
  action: Action
  onClose: () => void
  refresh: () => void
}) {
  const [selected, setSelected] = useState<TokenInfo["scopes"]>(
    token?.scopes ?? [...scopes],
  )
  const [expiry, setExpiry] = useState(localDate(token?.expires_at))
  const [secret, setSecret] = useState("")
  const revoking = mode === "撤销"
  const validDate = !expiry || Date.parse(expiry) > Date.now()
  const submit = useMutation({
    mutationFn: async () => {
      if (mode === "撤销") {
        await RpaService.revokeToken({ path: { token_id: token.token_id } })
        return
      }
      const body: TokenRequest = {
        scopes: selected,
        expires_at:
          token && expiry === localDate(token.expires_at)
            ? undefined
            : expiry
              ? new Date(expiry).toISOString()
              : null,
        rotate_token_id: token?.token_id,
      }
      // Keep the one-time value out of the query and mutation caches.
      const { data } = await RpaService.issueToken({ body })
      setSecret(data.token)
    },
    onSuccess: () => {
      if (revoking) {
        toast.success("Token 已撤销")
        onClose()
      }
      refresh()
    },
  })
  async function copy() {
    try {
      await navigator.clipboard.writeText(secret)
      toast.success("已复制 Token")
    } catch {
      toast.error("无法访问剪贴板，请手动复制。")
    }
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && !submit.isPending && onClose()}
    >
      <DialogContent
        className="grid-cols-1"
        showCloseButton={!submit.isPending && !secret}
        onInteractOutside={(e) => {
          if (secret) e.preventDefault()
        }}
      >
        <DialogHeader>
          <DialogTitle>
            {secret ? "请保存 RPA Token" : `${mode} Token`}
          </DialogTitle>
          <DialogDescription className="break-all">
            {secret
              ? "明文仅展示一次。关闭后无法再次查看，请妥善保存。"
              : mode === "撤销"
                ? `撤销后，使用此 Token 的客户端将无法继续拉取任务或提交回执。确认撤销 ${token.token_id} 吗？`
                : mode === "轮换"
                  ? `轮换后原 Token（${token.token_id}）立即失效，请及时更新客户端。`
                  : "为影刀客户端选择所需权限，明文仅在创建成功后展示一次。"}
          </DialogDescription>
        </DialogHeader>
        {secret ? (
          <>
            <code className="select-all break-all rounded-md bg-muted p-3 text-sm">
              {secret}
            </code>
            <DialogFooter>
              <Button variant="outline" onClick={copy}>
                <Copy />
                复制 Token
              </Button>
              <Button onClick={onClose}>已保存，关闭</Button>
            </DialogFooter>
          </>
        ) : (
          <form
            className="space-y-5"
            onSubmit={(event) => {
              event.preventDefault()
              if (!submit.isPending) submit.mutate()
            }}
          >
            {!revoking && (
              <fieldset
                className="space-y-4 text-sm"
                disabled={submit.isPending}
              >
                <legend className="mb-2 font-medium">作用域</legend>
                <div className="flex flex-wrap gap-5">
                  {scopes.map((scope) => (
                    <Label key={scope} htmlFor={scope}>
                      <Checkbox
                        id={scope}
                        checked={selected.includes(scope)}
                        onCheckedChange={(checked) =>
                          setSelected(
                            checked
                              ? [...selected, scope]
                              : selected.filter((s) => s !== scope),
                          )
                        }
                      />
                      {labels[scope]}
                    </Label>
                  ))}
                </div>
                <div className="space-y-2">
                  <Label htmlFor="expires">
                    过期时间（本地时间，留空长期有效）
                  </Label>
                  <Input
                    id="expires"
                    type="datetime-local"
                    max="9999-12-31T23:59"
                    value={expiry}
                    onChange={(e) => setExpiry(e.target.value)}
                  />
                </div>
                {!validDate && (
                  <p role="alert" className="text-destructive">
                    过期时间必须晚于当前时间。
                  </p>
                )}
              </fieldset>
            )}
            {submit.isError && (
              <p role="alert" className="text-sm text-destructive">
                {automationError(submit.error)}
              </p>
            )}
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={onClose}
                disabled={submit.isPending}
              >
                取消
              </Button>
              <LoadingButton
                type="submit"
                variant={mode === "创建" ? "default" : "destructive"}
                disabled={!revoking && (!selected.length || !validDate)}
                loading={submit.isPending}
              >
                确认{mode}
              </LoadingButton>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  )
}

export function Tokens() {
  const [page, setPage] = useState(1)
  const [action, setAction] = useState<Action>()
  const client = useQueryClient()
  const query = { skip: (page - 1) * limit, limit }
  const tokens = useQuery({
    queryKey: ["rpa", "tokens", query],
    queryFn: async ({ signal }) =>
      (await RpaService.listTokens({ query, signal })).data,
    gcTime: 0,
  })
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          Token 仅用于影刀客户端。列表只显示标识和授权信息。
        </p>
        <Button onClick={() => setAction({ mode: "创建" })}>
          <KeyRound />
          创建 Token
        </Button>
      </div>
      <QueryState
        query={tokens}
        empty={tokens.data?.count === 0 ? "尚未创建 RPA Token" : undefined}
      >
        <Table aria-label="RPA Token">
          <TableHeader>
            <TableRow>
              <TableHead>Token ID / 创建时间</TableHead>
              <TableHead>作用域</TableHead>
              <TableHead>状态</TableHead>
              <TableHead>过期时间</TableHead>
              <TableHead>最近使用</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {tokens.data?.data.map((token) => {
              const expired =
                token.expires_at && Date.parse(token.expires_at) <= Date.now()
              return (
                <TableRow key={token.token_id}>
                  <TableCell>
                    <code className="text-xs">{token.token_id}</code>
                    <p className="text-xs text-muted-foreground">
                      {time(token.created_at)}
                    </p>
                  </TableCell>
                  <TableCell>
                    {token.scopes.map((scope) => labels[scope]).join("、")}
                  </TableCell>
                  <TableCell>
                    <Badge
                      variant={
                        token.active && !expired ? "default" : "secondary"
                      }
                    >
                      {!token.active ? "已撤销" : expired ? "已过期" : "有效"}
                    </Badge>
                  </TableCell>
                  <TableCell>
                    {token.expires_at ? time(token.expires_at) : "长期有效"}
                  </TableCell>
                  <TableCell>{time(token.last_used_at)}</TableCell>
                  <TableCell className="text-right">
                    {token.active && (
                      <>
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={() => setAction({ mode: "轮换", token })}
                        >
                          轮换
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          className="text-destructive"
                          onClick={() => setAction({ mode: "撤销", token })}
                        >
                          撤销
                        </Button>
                      </>
                    )}
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
        <Pagination
          label="Token 分页"
          page={page}
          pageSize={limit}
          count={tokens.data?.count ?? 0}
          onChange={setPage}
        />
      </QueryState>
      {action && (
        <TokenDialog
          action={action}
          onClose={() => setAction(undefined)}
          refresh={() => {
            setPage(1)
            client.invalidateQueries({ queryKey: ["rpa", "tokens"] })
          }}
        />
      )}
    </div>
  )
}
