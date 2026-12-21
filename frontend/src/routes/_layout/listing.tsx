import { createFileRoute } from "@tanstack/react-router"
import { useState } from "react"
import { z } from "zod"
import { ProductPicker } from "@/components/Listing/ProductPicker"
import { Tasks } from "@/components/Listing/Tasks"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { BRAND_NAME } from "@/lib/brand"

const id = z.guid().optional().catch(undefined)

export const Route = createFileRoute("/_layout/listing")({
  component: Listing,
  validateSearch: z.object({ batchId: id, productId: id }),
  head: () => ({ meta: [{ title: `自动上架 · ${BRAND_NAME}` }] }),
})

function Listing() {
  const [tab, setTab] = useState("tasks")
  const ids = Route.useSearch()
  const navigate = Route.useNavigate()
  return (
    <div className="space-y-6" lang="zh-CN">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">自动上架</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          选择已通过审核的商品提交到目标平台。上架成功后，商品库会同步更新。
        </p>
      </div>
      <Tabs value={tab} onValueChange={setTab} className="gap-5">
        <TabsList aria-label="自动上架">
          <TabsTrigger value="tasks">上架任务</TabsTrigger>
          <TabsTrigger value="create">发起上架</TabsTrigger>
        </TabsList>
        <TabsContent value="tasks">
          <Tasks ids={ids} onSearch={(search) => navigate({ search })} />
        </TabsContent>
        <TabsContent value="create">
          <ProductPicker
            onSubmitted={async (batch) => {
              await navigate({ search: { batchId: batch.batch_id } })
              setTab("tasks")
            }}
          />
        </TabsContent>
      </Tabs>
    </div>
  )
}
