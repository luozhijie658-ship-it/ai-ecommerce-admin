import { Link } from "@tanstack/react-router"

import { BRAND_NAME } from "@/lib/brand"
import { cn } from "@/lib/utils"

interface LogoProps {
  variant?: "full" | "icon" | "responsive"
  className?: string
  asLink?: boolean
}

export function Logo({
  variant = "full",
  className,
  asLink = true,
}: LogoProps) {
  const content = (
    <span
      className={cn(
        "inline-flex items-center gap-2.5 whitespace-nowrap font-semibold text-foreground",
        className,
      )}
    >
      <img className="size-8 shrink-0" src="/assets/images/brand.svg" alt="" />
      <span
        className={cn(
          variant === "icon" && "sr-only",
          variant === "responsive" && "group-data-[collapsible=icon]:sr-only",
        )}
      >
        {BRAND_NAME}
      </span>
    </span>
  )

  return asLink ? (
    <Link className="inline-flex rounded-md" to="/">
      {content}
    </Link>
  ) : (
    content
  )
}
