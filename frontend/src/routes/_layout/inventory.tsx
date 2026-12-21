import { createFileRoute } from "@tanstack/react-router"
import { z } from "zod"
import { History } from "@/components/Inventory/History"
import { Stocks } from "@/components/Inventory/Stocks"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { BRAND_NAME } from "@/lib/brand"

const id = z.guid().optional().catch(undefined)
const tabName = z.enum(["stocks", "logs", "alerts"])

export const Route = createFileRoute("/_layout/inventory")({
  validateSearch: z.object({
    tab: tabName.optional().catch(undefined),
    productId: id,
    orderId: id,
  }),
  component: Inventory,
  head: () => ({ meta: [{ title: `库存管理 · ${BRAND_NAME}` }] }),
})

function Inventory() {
  const { tab = "stocks", productId, orderId } = Route.useSearch()
  const navigate = Route.useNavigate()
  const search = (ids: { productId?: string; orderId?: string }) =>
    navigate({ search: { tab, ...ids } })

  return (
    <div className="space-y-6" lang="zh-CN">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">库存管理</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          可售库存低于阈值时触发告警，补货至阈值或以上后自动解除。
        </p>
      </div>
      <Tabs
        value={tab}
        onValueChange={(value) =>
          navigate({ search: { tab: tabName.parse(value), productId } })
        }
        className="gap-5"
      >
        <TabsList aria-label="库存管理">
          <TabsTrigger value="stocks">商品库存</TabsTrigger>
          <TabsTrigger value="logs">库存流水</TabsTrigger>
          <TabsTrigger value="alerts">低库存告警</TabsTrigger>
        </TabsList>
        <TabsContent value={tab}>
          {tab === "stocks" ? (
            <Stocks productId={productId} onSearch={search} />
          ) : (
            <History
              key={tab}
              tab={tab}
              productId={productId}
              orderId={orderId}
              onSearch={search}
            />
          )}
        </TabsContent>
      </Tabs>
    </div>
  )
}
