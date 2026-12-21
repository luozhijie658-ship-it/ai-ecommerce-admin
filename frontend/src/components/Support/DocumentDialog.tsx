import {
  skipToken,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { useState } from "react"
import { toast } from "sonner"
import {
  type DocumentCreate,
  type DocumentDetail,
  type DocumentSummary,
  SupportService,
} from "@/client"
import { automationError, time } from "@/components/Automation/common"
import { QueryState } from "@/components/Automation/QueryState"
import { Button } from "@/components/ui/button"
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

export const documentKinds = {
  policy: "平台规则",
  faq: "售后常见问题",
} satisfies Record<DocumentCreate["kind"], string>

export type DocumentAction =
  | { mode: "create"; doc?: never }
  | { mode: "edit" | "view" | "delete"; doc: DocumentSummary }

const titles = {
  create: "新增文档",
  edit: "编辑文档",
  view: "文档全文",
  delete: "删除文档",
}

type Change =
  | { mode: "delete"; doc: DocumentSummary }
  | { mode: "save"; doc?: DocumentDetail; fields: DocumentCreate }

export function DocumentDialog({
  action,
  onClose,
  onCreated,
}: {
  action: DocumentAction
  onClose: () => void
  onCreated: () => void
}) {
  const client = useQueryClient()
  const { mode, doc } = action
  const detail = useQuery({
    queryKey: ["support", "document", doc?.id],
    queryFn:
      doc && mode !== "delete"
        ? async ({ signal }) =>
            (
              await SupportService.readDocument({
                path: { document_id: doc.id },
                signal,
              })
            ).data
        : skipToken,
    // Keep the editor and its expected version on the same snapshot until explicitly reloaded.
    staleTime: Infinity,
    gcTime: 0,
  })

  const mutation = useMutation({
    mutationFn: async (change: Change) => {
      if (change.mode === "delete") {
        await SupportService.deleteDocument({
          path: { document_id: change.doc.id },
          query: { expected_version: change.doc.version },
        })
        return
      }
      const { doc, fields } = change
      const { data } = doc
        ? await SupportService.updateDocument({
            path: { document_id: doc.id },
            body: { ...fields, expected_version: doc.version },
          })
        : await SupportService.createDocument({ body: fields })
      return data
    },
    onSuccess: (data) => {
      toast.success(
        data ? `文档已保存，共 ${data.chunk_count} 块` : "文档已删除",
      )
      if (mode === "create") onCreated()
      onClose()
    },
    onSettled: () =>
      client.invalidateQueries({ queryKey: ["support", "documents"] }),
  })
  const status = isAxiosError(mutation.error)
    ? mutation.error.response?.status
    : undefined
  const blocked = status === 409 || status === 404
  const pending = mutation.isPending

  function editor(document?: DocumentDetail) {
    return (
      <DocumentEditor
        key={document?.version}
        doc={document}
        onSave={(fields) =>
          mutation.mutate({ mode: "save", doc: document, fields })
        }
        onClose={onClose}
        pending={pending}
        blocked={blocked}
      />
    )
  }

  return (
    <Dialog open onOpenChange={(open) => !open && !pending && onClose()}>
      <DialogContent
        showCloseButton={!pending}
        className="max-h-[90dvh] overflow-y-auto sm:max-w-2xl"
      >
        <DialogHeader>
          <DialogTitle>{titles[mode]}</DialogTitle>
          <DialogDescription>
            {mode === "delete"
              ? "文档及其分块将永久删除，已有回答中的历史引用仍会保留。"
              : mode === "view"
                ? "以下为当前版本，历史回答保留提问时的引用。"
                : "按段落分块，保存后即可检索。"}
          </DialogDescription>
        </DialogHeader>
        {mutation.isError && (
          <div role="alert" className="space-y-2 text-sm text-destructive">
            <p>{automationError(mutation.error)}</p>
            {status === 409 && mode === "edit" && (
              <Button
                variant="outline"
                size="sm"
                disabled={detail.isFetching}
                onClick={async () => {
                  const result = await detail.refetch()
                  if (result.isSuccess) mutation.reset()
                }}
              >
                放弃草稿并加载最新版本
              </Button>
            )}
          </div>
        )}
        {mode === "create" ? (
          editor()
        ) : mode === "delete" ? (
          <>
            <p className="break-all rounded-md bg-muted p-3 text-sm">
              {doc.title} · 版本 {doc.version} · {doc.chunk_count} 块
            </p>
            <DialogFooter>
              <Button variant="outline" onClick={onClose} disabled={pending}>
                取消
              </Button>
              <LoadingButton
                variant="destructive"
                loading={pending}
                disabled={blocked}
                onClick={() => mutation.mutate({ mode: "delete", doc })}
              >
                确认删除
              </LoadingButton>
            </DialogFooter>
          </>
        ) : (
          <QueryState query={detail}>
            {detail.data &&
              (mode === "edit" ? (
                editor(detail.data)
              ) : (
                <article className="min-w-0 space-y-3">
                  <h2 className="break-all text-lg font-semibold">
                    {detail.data.title}
                  </h2>
                  <p className="text-sm text-muted-foreground">
                    {documentKinds[detail.data.kind]} · 版本{" "}
                    {detail.data.version} · {detail.data.chunk_count} 块 ·{" "}
                    {time(detail.data.updated_at)}
                  </p>
                  <p className="whitespace-pre-wrap break-all border-t pt-4 text-sm leading-7">
                    {detail.data.body}
                  </p>
                </article>
              ))}
          </QueryState>
        )}
      </DialogContent>
    </Dialog>
  )
}

function DocumentEditor({
  doc,
  onSave,
  onClose,
  pending,
  blocked,
}: {
  doc?: DocumentDetail
  onSave: (fields: DocumentCreate) => void
  onClose: () => void
  pending: boolean
  blocked: boolean
}) {
  const [kind, setKind] = useState<DocumentCreate["kind"]>(
    doc?.kind ?? "policy",
  )
  const [title, setTitle] = useState(doc?.title ?? "")
  const [body, setBody] = useState(doc?.body ?? "")
  const invalid = !title.trim() || !body.trim()
  return (
    <form
      className="space-y-4 min-w-0"
      onSubmit={(e) => {
        e.preventDefault()
        if (!invalid && !pending && !blocked)
          onSave({ kind, title: title.trim(), body: body.trim() })
      }}
    >
      <div className="flex flex-wrap items-center gap-3">
        <Label htmlFor="document-kind">文档类型</Label>
        <Select
          disabled={pending}
          value={kind}
          onValueChange={(value) => setKind(value as DocumentCreate["kind"])}
        >
          <SelectTrigger id="document-kind">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {Object.entries(documentKinds).map(([key, name]) => (
              <SelectItem key={key} value={key}>
                {name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        {doc && (
          <span className="text-sm text-muted-foreground">
            版本 {doc.version} · {doc.chunk_count} 块
          </span>
        )}
      </div>
      <div className="space-y-2">
        <Label htmlFor="document-title">文档标题</Label>
        <Input
          id="document-title"
          required
          maxLength={200}
          disabled={pending}
          placeholder="输入标题，最多 200 字"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
        />
      </div>
      <div className="space-y-2">
        <div className="flex items-center justify-between">
          <Label htmlFor="document-body">正文</Label>
          <span className="text-xs text-muted-foreground tabular-nums">
            {body.length} / 20000
          </span>
        </div>
        <textarea
          id="document-body"
          required
          maxLength={20000}
          disabled={pending}
          className="w-full rounded-md border border-input bg-transparent px-3 py-2 text-sm leading-6 shadow-xs focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-3 outline-none disabled:opacity-50"
          rows={10}
          placeholder="输入纯文本，段落之间用空行分隔"
          value={body}
          onChange={(e) => setBody(e.target.value)}
        />
      </div>
      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          onClick={onClose}
          disabled={pending}
        >
          取消
        </Button>
        <LoadingButton
          type="submit"
          loading={pending}
          disabled={invalid || blocked}
        >
          保存文档
        </LoadingButton>
      </DialogFooter>
    </form>
  )
}
