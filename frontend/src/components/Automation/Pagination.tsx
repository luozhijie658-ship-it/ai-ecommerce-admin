import { ChevronLeft, ChevronRight } from "lucide-react"
import { useEffect } from "react"
import { Button } from "@/components/ui/button"

interface PaginationProps {
  page: number
  pageSize: number
  count: number
  onChange: (page: number) => void
  label?: string
  disabled?: boolean
}

export function Pagination({
  page,
  pageSize,
  count,
  onChange,
  label = "分页",
  disabled,
}: PaginationProps) {
  const pages = Math.max(1, Math.ceil(count / pageSize))
  useEffect(() => {
    if (page > pages) onChange(pages)
  }, [page, pages, onChange])
  return (
    <nav
      aria-label={label}
      className="flex items-center justify-between text-sm text-muted-foreground"
    >
      <span aria-live="polite">共 {count} 条</span>
      <div className="flex items-center gap-3">
        <Button
          size="icon-sm"
          variant="outline"
          aria-label="上一页"
          disabled={disabled || page <= 1}
          onClick={() => onChange(page - 1)}
        >
          <ChevronLeft />
        </Button>
        <span className="tabular-nums">
          {page} / {pages}
        </span>
        <Button
          size="icon-sm"
          variant="outline"
          aria-label="下一页"
          disabled={disabled || page >= pages}
          onClick={() => onChange(page + 1)}
        >
          <ChevronRight />
        </Button>
      </div>
    </nav>
  )
}
