import {
  BookOpenText,
  Bot,
  Briefcase,
  ChartNoAxesCombined,
  ClipboardCheck,
  FileClock,
  Headset,
  Home,
  Package,
  ScanSearch,
  ShoppingBag,
  Store,
  Users,
  Warehouse,
} from "lucide-react"

import { SidebarAppearance } from "@/components/Common/Appearance"
import { Logo } from "@/components/Common/Logo"
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarHeader,
} from "@/components/ui/sidebar"
import useAuth from "@/hooks/useAuth"
import { type Item, Main } from "./Main"
import { User } from "./User"

const baseItems: Item[] = [
  { icon: Home, title: "经营数据看板", path: "/" },
  { icon: Package, title: "商品库管理", path: "/products" },
  { icon: ScanSearch, title: "自动选品", path: "/selection" },
  { icon: ChartNoAxesCombined, title: "自动比价", path: "/comparison" },
  { icon: ClipboardCheck, title: "人工审核", path: "/reviews" },
  { icon: Store, title: "自动上架", path: "/listing" },
  { icon: Bot, title: "影刀 RPA", path: "/rpa" },
  { icon: Warehouse, title: "库存管理", path: "/inventory" },
  { icon: ShoppingBag, title: "订单管理", path: "/orders" },
  { icon: Headset, title: "AI 智能客服", path: "/support" },
  { icon: BookOpenText, title: "知识库管理", path: "/support/documents" },
  { icon: Briefcase, title: "Items", path: "/items" },
]

export function AppSidebar() {
  const { user: currentUser } = useAuth()

  const items =
    currentUser?.role === "admin"
      ? [
          ...baseItems,
          { icon: FileClock, title: "审计日志", path: "/audit-logs" },
          { icon: Users, title: "Admin", path: "/admin" },
        ]
      : baseItems

  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="px-4 py-6 group-data-[collapsible=icon]:px-0 group-data-[collapsible=icon]:items-center">
        <Logo variant="responsive" />
      </SidebarHeader>
      <SidebarContent>
        <Main items={items} />
      </SidebarContent>
      <SidebarFooter>
        <SidebarAppearance />
        <User user={currentUser} />
      </SidebarFooter>
    </Sidebar>
  )
}

export default AppSidebar
