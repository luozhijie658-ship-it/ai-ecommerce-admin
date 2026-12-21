import { createFileRoute } from "@tanstack/react-router"
import { Overview } from "@/components/Comparison/Overview"
import { BRAND_NAME } from "@/lib/brand"

export const Route = createFileRoute("/_layout/comparison")({
  component: Overview,
  head: () => ({ meta: [{ title: `自动比价 · ${BRAND_NAME}` }] }),
})
