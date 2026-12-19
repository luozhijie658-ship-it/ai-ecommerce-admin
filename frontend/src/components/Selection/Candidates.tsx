import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Search } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { SelectionService } from "@/client"
import {
  money,
  platforms,
  showError,
  time,
} from "@/components/Automation/common"
import { FilterSelect } from "@/components/Automation/FilterSelect"
import { Pagination } from "@/components/Automation/Pagination"
import { QueryState } from "@/components/Automation/QueryState"
import { ProductDialog } from "@/components/Products/ProductDialog"
import { ProductImage } from "@/components/Products/ProductImage"
import { productQuery, statuses } from "@/components/Products/products"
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

const pageSize = 20
const imports = { yes: "已导入", no: "未导入" }
interface Fields {
  q: string
  category: string
  source_platform?: keyof typeof platforms
  imported?: keyof typeof imports
}
const empty: Fields = { q: "", category: "" }

interface CandidatesProps {
  admin: boolean
  firstRun?: string
  onClearRun: () => void
}

export function Candidates({ admin, firstRun, onClearRun }: CandidatesProps) {
  const client = useQueryClient()
  const [page, setPage] = useState(1)
  const [fields, setFields] = useState(empty)
  const [filters, setFilters] = useState(empty)
  const [detail, setDetail] = useState<string>()
  const query = {
    q: filters.q.trim() || undefined,
    category: filters.category.trim() || undefined,
    source_platform: filters.source_platform,
    imported: filters.imported ? filters.imported === "yes" : undefined,
    first_run_id: firstRun,
    skip: (page - 1) * pageSize,
    limit: pageSize,
  }
  const candidates = useQuery({
    queryKey: ["selection", "candidates", query],
    queryFn: async ({ signal }) =>
      (await SelectionService.readCandidates({ query, signal })).data,
  })
  const add = useMutation({
    mutationFn: (id: string) =>
      SelectionService.importCandidate({ path: { candidate_id: id } }),
    onSuccess: ({ data }) => {
      client.setQueryData(productQuery(data.id).queryKey, data)
      // A concurrent import can return a product that has already been reviewed.
      toast.success(
        data.status === "pending_review"
          ? "已导入商品库，进入待审核（pending_review）"
          : `商品已导入，当前状态为${statuses[data.status].label}`,
        {
          action: { label: "查看详情", onClick: () => setDetail(data.id) },
        },
      )
    },
    onError: showError,
    onSettled: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ["selection", "candidates"] }),
        client.invalidateQueries({ queryKey: ["products", "list"] }),
      ])
    },
  })

  return (
    <div className="space-y-4">
      <form
        aria-label="搜索候选商品"
        className="grid grid-cols-2 gap-3 lg:flex lg:flex-wrap"
        onSubmit={(event) => {
          event.preventDefault()
          setPage(1)
          setFilters(fields)
        }}
      >
        <div className="relative col-span-2 lg:min-w-44 lg:flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 size-4 text-muted-foreground" />
          <Input
            aria-label="商品名称"
            type="search"
            className="pl-9"
            maxLength={255}
            placeholder="搜索候选商品名称"
            value={fields.q}
            onChange={(e) => setFields({ ...fields, q: e.target.value })}
          />
        </div>
        <Input
          aria-label="类目"
          className="col-span-2 lg:w-32"
          maxLength={100}
          placeholder="类目"
          value={fields.category}
          onChange={(e) => setFields({ ...fields, category: e.target.value })}
        />
        <FilterSelect
          label="来源平台"
          className="max-lg:w-full"
          all="全部平台"
          value={fields.source_platform}
          options={platforms}
          onChange={(source_platform) =>
            setFields({ ...fields, source_platform })
          }
        />
        <FilterSelect
          label="导入状态"
          className="max-lg:w-full"
          all="全部状态"
          value={fields.imported}
          options={imports}
          onChange={(imported) => setFields({ ...fields, imported })}
        />
        <Button type="submit" variant="secondary">
          搜索
        </Button>
        <Button
          type="button"
          variant="outline"
          onClick={() => {
            setFields(empty)
            setFilters(empty)
            setPage(1)
            onClearRun()
          }}
        >
          重置
        </Button>
      </form>
      {firstRun && (
        <Button
          variant="secondary"
          size="sm"
          title={firstRun}
          onClick={() => {
            setPage(1)
            onClearRun()
          }}
        >
          首次收录批次 {firstRun.slice(0, 8)} ×
        </Button>
      )}
      <p className="text-sm text-muted-foreground">
        这里只保留去重后的候选商品。重复抓取的数量请在执行日志中查看。
      </p>
      <QueryState
        query={candidates}
        empty={
          candidates.data?.count === 0 ? "暂无符合条件的候选商品" : undefined
        }
      >
        <Table aria-label="候选商品">
          <TableHeader className="max-xl:sr-only">
            <TableRow>
              <TableHead>商品名称 / 类目</TableHead>
              <TableHead>来源平台</TableHead>
              <TableHead className="text-right">成本价</TableHead>
              <TableHead className="text-right">售价</TableHead>
              <TableHead>首次收录</TableHead>
              <TableHead>状态</TableHead>
              <TableHead className="text-right">操作</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {candidates.data?.data.map((item) => (
              <TableRow
                key={item.id}
                className="max-xl:grid max-xl:grid-cols-[minmax(0,1fr)_auto] max-xl:items-center max-xl:gap-y-3 max-xl:p-4 max-xl:[&>td]:p-0"
              >
                <TableCell className="min-w-0">
                  <div className="flex items-center gap-3">
                    <ProductImage
                      className="size-12 rounded-lg border"
                      alt=""
                      src={item.image_url}
                    />
                    <div className="min-w-0 xl:w-32 2xl:w-52">
                      <p className="truncate font-medium" title={item.name}>
                        {item.name}
                      </p>
                      <p
                        className="mt-1 truncate text-xs text-muted-foreground"
                        title={item.category}
                      >
                        {item.category}
                      </p>
                    </div>
                  </div>
                </TableCell>
                <TableCell className="max-xl:col-span-2">
                  {platforms[item.source_platform as keyof typeof platforms] ??
                    item.source_platform}
                  {item.external_id && (
                    <span
                      className="text-xs text-muted-foreground max-xl:ml-2 xl:mt-1 xl:block xl:max-w-24 xl:truncate max-xl:whitespace-normal max-xl:break-all"
                      title={item.external_id}
                    >
                      {item.external_id}
                    </span>
                  )}
                </TableCell>
                <TableCell className="tabular-nums text-muted-foreground xl:text-right">
                  <span className="xl:hidden">成本价　</span>
                  {money(item.cost_price)}
                </TableCell>
                <TableCell className="text-right font-semibold tabular-nums">
                  <span className="xl:hidden">售价　</span>
                  {money(item.sale_price)}
                </TableCell>
                <TableCell className="text-xs text-muted-foreground max-xl:col-span-2">
                  <span className="xl:hidden">首次收录 </span>
                  {time(item.created_at)}
                  <span className="mt-1 block" title={item.first_run_id}>
                    批次 {item.first_run_id.slice(0, 8)}
                  </span>
                </TableCell>
                <TableCell className="max-xl:col-start-2 max-xl:row-start-1">
                  <div className="flex flex-col items-start gap-1">
                    <Badge variant="outline">已去重</Badge>
                    <Badge
                      variant={item.imported ? "default" : "secondary"}
                      title={item.imported ? time(item.imported_at) : undefined}
                    >
                      {item.imported ? "已导入" : "未导入"}
                    </Badge>
                  </div>
                </TableCell>
                <TableCell className="text-right max-xl:col-span-2">
                  {!item.imported ? (
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={add.isPending}
                      onClick={() => add.mutate(item.id)}
                    >
                      导入商品库
                    </Button>
                  ) : item.product_id ? (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => setDetail(item.product_id ?? undefined)}
                    >
                      查看商品
                    </Button>
                  ) : (
                    <span className="text-muted-foreground">商品已删除</span>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <Pagination
          label="候选商品分页"
          page={page}
          pageSize={pageSize}
          count={candidates.data?.count ?? 0}
          onChange={setPage}
        />
      </QueryState>
      {detail && (
        <ProductDialog
          id={detail}
          admin={admin}
          mode="detail"
          onClose={() => setDetail(undefined)}
        />
      )}
    </div>
  )
}
