import type { ReactNode } from "react"
import { cn } from "@/lib/utils"

interface EmptyStateProps {
  title: string
  description?: string
  children?: ReactNode
  className?: string
}

export function EmptyState({
  title,
  description,
  children,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        "flex flex-col items-center gap-2 rounded-lg border bg-card px-4 py-10 text-center text-sm whitespace-normal",
        className,
      )}
    >
      <svg
        aria-hidden="true"
        viewBox="0 0 120 84"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
        className="mb-1 w-28 max-w-full text-primary"
      >
        <title>空收件箱</title>
        <circle
          cx="60"
          cy="41"
          r="38"
          fill="currentColor"
          fillOpacity=".05"
          stroke="none"
        />
        <ellipse
          cx="60"
          cy="72"
          rx="47"
          ry="4"
          fill="currentColor"
          fillOpacity=".08"
          stroke="none"
        />
        <path
          d="M25 49 36 29h48l11 20v19H25z"
          fill="currentColor"
          fillOpacity=".1"
          strokeOpacity=".45"
        />
        <g transform="rotate(-8 60 40)">
          <rect
            x="38"
            y="12"
            width="44"
            height="52"
            rx="6"
            fill="var(--card)"
            strokeOpacity=".65"
          />
          <path
            d="M48 24h13M48 32h24M48 40h18"
            strokeOpacity=".45"
            strokeWidth="3"
          />
        </g>
        <path
          d="M25 49h21l5 8h18l5-8h21v16a5 5 0 0 1-5 5H30a5 5 0 0 1-5-5z"
          fill="color-mix(in srgb, currentColor 8%, var(--card))"
        />
        <path d="M92 16v8m-4-4h8M17 30v6m-3-3h6M99 34h4" strokeOpacity=".6" />
      </svg>
      <p className="font-medium text-card-foreground">{title}</p>
      {description && <p className="text-muted-foreground">{description}</p>}
      {children}
    </div>
  )
}
