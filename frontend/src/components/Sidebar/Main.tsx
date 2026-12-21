import { Link, useLocation } from "@tanstack/react-router"
import type { LucideIcon } from "lucide-react"
import {
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"

export type Item = {
  icon: LucideIcon
  title: string
  path: string
}

export function Main({ label, items }: { label: string; items: Item[] }) {
  const { isMobile, setOpenMobile } = useSidebar()
  const currentPath = useLocation({ select: (location) => location.pathname })

  return (
    <SidebarGroup className="px-3">
      <SidebarGroupLabel className="px-3 text-xs tracking-wide text-muted-foreground group-data-[collapsible=icon]:hidden">
        {label}
      </SidebarGroupLabel>
      <SidebarGroupContent>
        <SidebarMenu className="gap-0.5">
          {items.map((item) => (
            <SidebarMenuItem key={item.path}>
              <SidebarMenuButton
                className="h-9 gap-3 rounded-md px-3"
                tooltip={item.title}
                isActive={currentPath === item.path}
                asChild
              >
                <Link
                  to={item.path}
                  activeOptions={{ exact: true, includeSearch: false }}
                  onClick={() => {
                    if (isMobile) setOpenMobile(false)
                  }}
                >
                  <item.icon />
                  <span>{item.title}</span>
                </Link>
              </SidebarMenuButton>
            </SidebarMenuItem>
          ))}
        </SidebarMenu>
      </SidebarGroupContent>
    </SidebarGroup>
  )
}
