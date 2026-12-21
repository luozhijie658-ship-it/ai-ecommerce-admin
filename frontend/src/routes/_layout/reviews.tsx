import { createFileRoute } from "@tanstack/react-router"
import { z } from "zod"
import { ReviewQueue } from "@/components/Reviews/ReviewQueue"
import { BRAND_NAME } from "@/lib/brand"

const filters = z.object({
  productId: z.guid().optional().catch(undefined),
  q: z.string().max(255).optional().catch(undefined),
  category: z.string().max(100).optional().catch(undefined),
  source_platform: z.string().max(100).optional().catch(undefined),
})

export const Route = createFileRoute("/_layout/reviews")({
  validateSearch: filters,
  component: Reviews,
  head: () => ({ meta: [{ title: `人工审核 · ${BRAND_NAME}` }] }),
})

function Reviews() {
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  return (
    <ReviewQueue
      key={JSON.stringify(search)}
      filters={search}
      onSearch={(values) => navigate({ search: values })}
    />
  )
}
