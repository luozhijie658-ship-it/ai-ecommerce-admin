import { useQuery } from "@tanstack/react-query"
import { createFileRoute } from "@tanstack/react-router"
import { CheckCircle2, Plus, RefreshCw, Search } from "lucide-react"
import { useState } from "react"
import { type DocumentSummary, SupportService } from "@/client"
import { time } from "@/components/Automation/common"
import { FilterSelect } from "@/components/Automation/FilterSelect"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import {
  type DocumentAction,
  DocumentDialog,
  documentKinds,
} from "@/components/Support/DocumentDialog"
import { Badge } from "@/components/ui/badge"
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
import useAuth from "@/hooks/useAuth"
import { BRAND_NAME } from "@/lib/brand"

export const Route = createFileRoute("/_layout/support_/documents")({
  component: Documents,
  head: () => ({ meta: [{ title: `知识库管理 · ${BRAND_NAME}` }] }),
})

const limit = 10

function Documents() {
  const { user } = useAuth()
  const admin = user?.role === "admin"
  const [action, setAction] = useState<DocumentAction>()
  const [kind, setKind] = useState<DocumentSummary["kind"]>()
  const [keyword, setKeyword] = useState("")
  const [q, setQuery] = useState("")
  const [page, setPage] = useState(1)

  const query = { kind, q: q || undefined, skip: (page - 1) * limit, limit }
  const documents = useQuery({
    queryKey: ["support", "documents", query],
    queryFn: async ({ signal }) =>
      (await SupportService.readDocuments({ query, signal })).data,
  })

  function reset() {
    setKeyword("")
    setQuery("")
    setKind(undefined)
    setPage(1)
  }

  return (
    <div className="space-y-6" lang="zh-CN">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">知识库管理</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {admin
              ? "维护平台规则与售后常见问题。保存后系统会自动分块，供 AI 客服检索。"
              : "可查看平台规则与售后常见问题。仅管理员可修改知识库。"}
          </p>
        </div>
        {admin ? (
          <Button onClick={() => setAction({ mode: "create" })}>
            <Plus />
            新增文档
          </Button>
        ) : (
          <Badge variant="outline">只读</Badge>
        )}
      </div>
      <form
        className="flex flex-wrap items-center gap-2"
        onSubmit={(event) => {
          event.preventDefault()
          setQuery(keyword.trim())
          setPage(1)
        }}
      >
        <div className="flex w-full items-center gap-2 sm:max-w-sm">
          <Input
            type="search"
            aria-label="搜索文档标题或正文"
            placeholder="搜索文档标题或正文"
            maxLength={255}
            value={keyword}
            onChange={(e) => setKeyword(e.target.value)}
          />
          <Button type="submit" variant="secondary">
            <Search />
            搜索
          </Button>
        </div>
        <FilterSelect
          label="文档类型"
          all="全部类型"
          options={documentKinds}
          value={kind}
          onChange={(value) => {
            setKind(value)
            setPage(1)
          }}
        />
        <Button type="button" variant="outline" onClick={reset}>
          重置
        </Button>
        <Button
          className="ml-auto"
          type="button"
          variant="outline"
          disabled={documents.isFetching}
          onClick={() => documents.refetch()}
        >
          <RefreshCw />
          刷新
        </Button>
      </form>
      <QueryState
        query={documents}
        empty={
          documents.data?.count === 0
            ? kind || q
              ? "暂无符合条件的文档"
              : "知识库暂无文档"
            : undefined
        }
      >
        <Table aria-label="知识文档">
          <TableHeader className="max-lg:sr-only">
            <TableRow>
              <TableHead>文档标题</TableHead>
              <TableHead>类型</TableHead>
              <TableHead>分块状态</TableHead>
              <TableHead>更新时间</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {documents.data?.data.map((doc) => (
              <TableRow
                key={doc.id}
                className="max-lg:grid max-lg:grid-cols-[1fr_auto] max-lg:items-center max-lg:gap-3 max-lg:p-4 max-lg:[&>td]:p-0"
              >
                <TableCell className="min-w-0 lg:max-w-72">
                  <p className="break-all whitespace-normal font-medium">
                    {doc.title}
                  </p>
                  <p className="mt-1 text-xs text-muted-foreground">
                    版本 {doc.version}
                  </p>
                </TableCell>
                <TableCell className="max-lg:text-right">
                  <Badge variant="secondary">{documentKinds[doc.kind]}</Badge>
                </TableCell>
                <TableCell>
                  {doc.chunk_count > 0 ? (
                    <span className="inline-flex items-center gap-1.5">
                      <CheckCircle2 className="size-4 text-emerald-600 dark:text-emerald-400" />
                      已分块 · {doc.chunk_count} 块
                    </span>
                  ) : (
                    "未分块 · 0 块"
                  )}
                </TableCell>
                <TableCell className="text-muted-foreground max-lg:text-right max-lg:text-xs">
                  {time(doc.updated_at)}
                </TableCell>
                <TableCell className="max-lg:col-span-2">
                  <div className="flex justify-end gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setAction({ mode: "view", doc })}
                    >
                      查看全文
                    </Button>
                    {admin && (
                      <>
                        <Button
                          variant="outline"
                          size="sm"
                          onClick={() => setAction({ mode: "edit", doc })}
                        >
                          编辑
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="text-destructive hover:text-destructive"
                          onClick={() => setAction({ mode: "delete", doc })}
                        >
                          删除
                        </Button>
                      </>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Pagination
          label="知识文档分页"
          page={page}
          pageSize={limit}
          count={documents.data?.count ?? 0}
          onChange={setPage}
        />
      </QueryState>
      {action && (admin || action.mode === "view") && (
        <DocumentDialog
          action={action}
          onClose={() => setAction(undefined)}
          onCreated={reset}
        />
      )}
    </div>
  )
}
