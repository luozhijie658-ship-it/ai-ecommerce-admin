import { LoaderCircle } from "lucide-react"
import type { ReactNode } from "react"
import { Button } from "@/components/ui/button"
import { automationError } from "./common"

interface QueryStateProps {
  query: {
    isPending: boolean
    isError: boolean
    error: unknown
    refetch: () => unknown
  }
  empty?: string
  children: ReactNode
}

export function QueryState({ query, empty, children }: QueryStateProps) {
  if (query.isPending)
    return (
      <div
        role="status"
        className="flex justify-center gap-2 py-12 text-sm text-muted-foreground"
      >
        <LoaderCircle className="size-5 animate-spin" />
        正在加载…
      </div>
    )
  if (query.isError)
    return (
      <div
        role="alert"
        className="space-y-3 rounded-lg border py-10 text-center text-sm"
      >
        <p>{automationError(query.error)}</p>
        <Button variant="outline" onClick={() => query.refetch()}>
          重试
        </Button>
      </div>
    )
  if (empty)
    return (
      <div className="rounded-lg border px-4 py-12 text-center text-sm text-muted-foreground">
        {empty}
      </div>
    )
  return children
}
