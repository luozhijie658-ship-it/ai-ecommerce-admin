import { useMutation, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { Send } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import {
  type ListingPayload,
  type ProductPublic,
  type ReportPayload,
  RpaService,
  type rpaCreateTaskData,
  type app__rpa__Summary as Summary,
} from "@/client"
import { automationError, platforms } from "@/components/Automation/common"
import { ProductPicker } from "@/components/Automation/ProductPicker"
import { useIdempotencyKey } from "@/components/Automation/useIdempotencyKey"
import { Input } from "@/components/ui/input"
import { LoadingButton } from "@/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"
import { providers, scenarios } from "./rpa"

function Choice<T extends string>({
  label,
  options,
  value,
  onChange,
}: {
  label: string
  options: Record<T, string>
  value: T
  onChange: (value: T) => void
}) {
  return (
    <div className="grid gap-2">
      <span>{label}</span>
      <Select value={value} onValueChange={(v) => onChange(v as T)}>
        <SelectTrigger aria-label={label} className="w-full">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {(Object.keys(options) as T[]).map((key) => (
            <SelectItem value={key} key={key}>
              {options[key]}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}

export function TaskForm({ onSubmitted }: { onSubmitted: () => void }) {
  const client = useQueryClient()
  const { keyFor, reset } = useIdempotencyKey()
  const [scenario, setScenario] = useState<Summary["scenario"]>("listing_form")
  const [provider, setProvider] = useState<Summary["provider"] | "default">(
    "default",
  )
  const [products, setProducts] = useState<ProductPublic[]>([])
  const [platform, setPlatform] = useState<ListingPayload["platform"]>("jd")
  const [format, setFormat] = useState<ReportPayload["format"]>("csv")
  const [from, setFrom] = useState("")
  const [to, setTo] = useState("")
  const listing = scenario === "listing_form"
  const invalidDates = !listing && from && to && from > to

  const submit = useMutation({
    mutationFn: (body: rpaCreateTaskData["body"]) =>
      RpaService.createTask({
        headers: { "Idempotency-Key": keyFor(body) },
        body,
      }),
    onSuccess: ({ data }) => {
      reset()
      toast.success(
        `${providers[data.provider]}${scenarios[data.scenario]}任务已受理`,
      )
      client.invalidateQueries({ queryKey: ["rpa", "tasks"] })
      onSubmitted()
    },
    onError: (error) => {
      if (
        listing &&
        isAxiosError(error) &&
        [404, 409].includes(error.response?.status ?? 0)
      ) {
        setProducts([])
        client.invalidateQueries({ queryKey: ["products", "list"] })
      }
    },
  })
  const blocked = listing
    ? !products.length || products.length > 100
    : !!invalidDates
  return (
    <div className="space-y-5 text-sm">
      <form
        id="rpa-create"
        onChange={() => {
          if (submit.isError) submit.reset()
        }}
        aria-label="创建 RPA 任务"
        onSubmit={(event) => {
          event.preventDefault()
          if (blocked || submit.isPending) return
          const fields = new FormData(event.currentTarget)
          submit.mutate({
            scenario,
            provider: provider === "default" ? undefined : provider,
            max_retries: Number(fields.get("max_retries")),
            payload: listing
              ? {
                  schema_version: 1,
                  platform,
                  products: products.map((item) => ({
                    product_id: item.id,
                    product_version: item.version,
                    name: item.name,
                    category: item.category,
                    image_url: item.image_url,
                    sale_price: item.sale_price,
                  })),
                }
              : {
                  report_type: "sales",
                  format,
                  filters: { from: from || undefined, to: to || undefined },
                },
          })
        }}
      >
        <fieldset
          disabled={submit.isPending}
          className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4"
        >
          <Choice
            label="任务类型"
            options={scenarios}
            value={scenario}
            onChange={setScenario}
          />
          <Choice
            label="执行方式"
            options={{ default: "跟随服务端", ...providers }}
            value={provider}
            onChange={setProvider}
          />
          {listing ? (
            <Choice
              label="目标平台"
              options={platforms}
              value={platform}
              onChange={setPlatform}
            />
          ) : (
            <Choice
              label="文件格式"
              options={{ csv: "CSV", xlsx: "Excel（XLSX）" }}
              value={format}
              onChange={setFormat}
            />
          )}
          <label className="grid gap-2" htmlFor="rpa-retries">
            最大重试次数
            <Input
              id="rpa-retries"
              type="number"
              name="max_retries"
              required
              min={0}
              max={10}
              defaultValue={2}
            />
          </label>
          {!listing && (
            <>
              <label className="grid gap-2" htmlFor="rpa-start">
                开始日期
                <Input
                  id="rpa-start"
                  type="date"
                  max="9999-12-31"
                  value={from}
                  onChange={(e) => setFrom(e.target.value)}
                />
              </label>
              <label className="grid gap-2" htmlFor="rpa-end">
                结束日期
                <Input
                  id="rpa-end"
                  type="date"
                  max="9999-12-31"
                  value={to}
                  onChange={(e) => setTo(e.target.value)}
                />
              </label>
            </>
          )}
        </fieldset>
      </form>

      {provider === "yingdao" && (
        <p role="status" className="text-amber-700 dark:text-amber-400">
          请确认已配置影刀客户端地址和有效的签名令牌。配置不完整时任务会失败，不会自动切换为模拟执行。
        </p>
      )}
      <p className="text-muted-foreground">
        {listing
          ? "请选择 1 至 100 件已通过审核的商品。任务按提交时的商品版本填表，模拟执行不会发布到真实平台。"
          : "按 UTC 支付日期导出销售报表，包含开始和结束当天。留空表示不限制日期，模拟执行仅导出样例数据。"}
      </p>
      {listing && (
        <ProductPicker
          status="approved"
          selected={products}
          onChange={setProducts}
          disabled={submit.isPending}
        />
      )}
      {(invalidDates || submit.isError) && (
        <p role="alert" className="text-destructive">
          {invalidDates
            ? "报表开始日期不得晚于结束日期。"
            : automationError(submit.error)}
        </p>
      )}
      <div className="flex flex-wrap items-center justify-end gap-3">
        {listing && (
          <span className="text-muted-foreground">
            已选 {products.length} 件商品
          </span>
        )}
        <LoadingButton
          form="rpa-create"
          type="submit"
          disabled={blocked}
          loading={submit.isPending}
        >
          <Send />
          提交任务
        </LoadingButton>
      </div>
    </div>
  )
}
