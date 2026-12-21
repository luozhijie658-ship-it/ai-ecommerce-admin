import * as React from "react"
import { Slot } from "@radix-ui/react-slot"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils"

const badgeVariants = cva(
  "inline-flex items-center justify-center rounded-full border px-2.5 py-0.5 text-xs leading-4 font-medium w-fit whitespace-nowrap shrink-0 [&>svg]:size-3 gap-1.5 [&>svg]:pointer-events-none focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] aria-invalid:ring-destructive/20 dark:aria-invalid:ring-destructive/40 aria-invalid:border-destructive transition-colors",
  {
    variants: {
      variant: {
        default:
          "border-primary/15 bg-primary/10 text-primary [a&]:hover:bg-primary/15",
        secondary:
          "border-transparent bg-muted text-muted-foreground [a&]:hover:bg-accent",
        success:
          "border-emerald-500/15 bg-emerald-500/10 text-emerald-800 dark:text-emerald-300 [a&]:hover:bg-emerald-500/15",
        info:
          "border-sky-500/15 bg-sky-500/10 text-sky-800 dark:text-sky-300 [a&]:hover:bg-sky-500/15",
        warning:
          "border-amber-500/20 bg-amber-500/10 text-amber-800 dark:text-amber-300 [a&]:hover:bg-amber-500/15",
        destructive:
          "border-rose-500/15 bg-rose-500/10 text-rose-700 dark:text-rose-300 [a&]:hover:bg-rose-500/15 focus-visible:ring-destructive/20 dark:focus-visible:ring-destructive/40",
        outline:
          "text-foreground [a&]:hover:bg-accent [a&]:hover:text-accent-foreground",
      },
    },
    defaultVariants: {
      variant: "default",
    },
  }
)

function Badge({
  className,
  variant,
  asChild = false,
  ...props
}: React.ComponentProps<"span"> &
  VariantProps<typeof badgeVariants> & { asChild?: boolean }) {
  const Comp = asChild ? Slot : "span"

  return (
    <Comp
      data-slot="badge"
      className={cn(badgeVariants({ variant }), className)}
      {...props}
    />
  )
}

export { Badge, badgeVariants }
