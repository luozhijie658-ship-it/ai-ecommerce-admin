import { CircleAlert } from "lucide-react"
import type { ReactNode } from "react"
import { EmptyState } from "@/components/Common/EmptyState"
import { Button } from "@/components/ui/button"
import { ListSkeleton } from "@/components/ui/skeleton"
import { automationError } from "./common"

interface QueryStateProps {
  query: {
    isPending: boolean
    isError: boolean
    error: unknown
    refetch: () => unknown
  }
  empty?: string
  loading?: ReactNode
  children: ReactNode
}

export function QueryState({
  query,
  empty,
  loading,
  children,
}: QueryStateProps) {
  if (query.isPending) return loading ?? <ListSkeleton />
  if (query.isError)
    return (
      <div
        role="alert"
        className="space-y-3 rounded-lg border bg-card px-4 py-10 text-center text-sm"
      >
        <CircleAlert
          aria-hidden="true"
          className="mx-auto size-6 text-destructive"
        />
        <p>{automationError(query.error)}</p>
        <Button variant="outline" onClick={() => query.refetch()}>
          重试
        </Button>
      </div>
    )
  if (empty) return <EmptyState title={empty} />
  return children
}
