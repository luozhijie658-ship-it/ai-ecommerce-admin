import { cn } from "@/lib/utils"

function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      className={cn("rounded-md bg-muted-foreground/12 motion-safe:animate-pulse", className)}
      {...props}
    />
  )
}

function ListSkeleton({ label = "正在加载…" }: { label?: string }) {
  return (
    <div
      role="status"
      className="@container divide-y overflow-hidden rounded-lg border bg-card"
    >
      <span className="sr-only">{label}</span>
      <div aria-hidden="true" className="bg-muted/60 px-4 py-3.5">
        <Skeleton className="h-3 w-20" />
      </div>
      {["w-3/4", "w-1/2", "w-2/3"].map((width) => (
        <div key={width} aria-hidden="true" className="flex items-center gap-4 px-4 py-3.5">
          <Skeleton className="size-9 shrink-0 rounded-md" />
          <div className="flex-1 space-y-2">
            <Skeleton className={cn("h-3", width)} />
            <Skeleton className="h-2.5 w-1/3" />
          </div>
          <Skeleton className="hidden h-3 w-1/5 @md:block" />
          <Skeleton className="hidden h-3 w-1/6 @2xl:block" />
          <Skeleton className="h-5 w-14 rounded-full" />
        </div>
      ))}
    </div>
  )
}

export { ListSkeleton, Skeleton }
