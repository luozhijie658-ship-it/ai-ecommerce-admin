import {
  createFileRoute,
  Outlet,
  redirect,
  useLocation,
} from "@tanstack/react-router"
import { CalendarDays, ChevronRight } from "lucide-react"

import { Footer } from "@/components/Common/Footer"
import AppSidebar, { navigation } from "@/components/Sidebar/AppSidebar"
import {
  SidebarInset,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar"
import { isLoggedIn } from "@/hooks/useAuth"
import { currentUserQuery, queryClient } from "@/lib/session"

export const Route = createFileRoute("/_layout")({
  component: Layout,
  beforeLoad: async () => {
    if (!isLoggedIn()) {
      throw redirect({
        to: "/login",
      })
    }
    const user = await queryClient.fetchQuery({
      ...currentUserQuery,
      staleTime: 0,
    })
    return { user }
  },
})

function PageHeader() {
  const path = useLocation({ select: (location) => location.pathname })
  const group = navigation.find((group) =>
    group.items.some((item) => item.path === path),
  )
  const current = group?.items.find((item) => item.path === path)?.title
  return (
    <header className="sticky top-0 z-10 flex h-16 shrink-0 items-center gap-3 border-b bg-card/90 px-4 text-sm backdrop-blur-xl md:px-6">
      <SidebarTrigger className="size-8 text-muted-foreground" />
      <div className="h-4 w-px bg-border" />
      {group && (
        <>
          <span className="hidden text-muted-foreground sm:inline">
            {group.label}
          </span>
          <ChevronRight className="hidden size-3.5 text-muted-foreground sm:block" />
        </>
      )}
      <span className="font-medium">
        {current ?? (path === "/settings" ? "个人设置" : "个人条目")}
      </span>
      <span className="ml-auto hidden items-center gap-2 text-[13px] text-muted-foreground sm:flex">
        <CalendarDays className="size-4" />
        {new Date().toLocaleDateString("zh-CN", {
          year: "numeric",
          month: "long",
          day: "numeric",
          weekday: "short",
        })}
      </span>
    </header>
  )
}

function Layout() {
  return (
    <SidebarProvider>
      <AppSidebar />
      <SidebarInset className="min-w-0">
        <PageHeader />
        <div className="min-w-0 flex-1 p-4 md:p-6 xl:p-8">
          <div className="mx-auto max-w-7xl">
            <Outlet />
          </div>
        </div>
        <Footer />
      </SidebarInset>
    </SidebarProvider>
  )
}
