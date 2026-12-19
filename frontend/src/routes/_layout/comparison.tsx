import { createFileRoute } from "@tanstack/react-router"
import { Overview } from "@/components/Comparison/Overview"

export const Route = createFileRoute("/_layout/comparison")({
  component: Overview,
  head: () => ({ meta: [{ title: "自动比价 · 电商管理后台" }] }),
})
