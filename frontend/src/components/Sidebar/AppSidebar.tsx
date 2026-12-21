import {
  BookOpenText,
  Bot,
  ChartNoAxesCombined,
  ClipboardCheck,
  FileClock,
  Headset,
  LayoutDashboard,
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

type Group = { label: string; items: Item[]; adminOnly?: boolean }

export const navigation: Group[] = [
  {
    label: "经营总览",
    items: [{ icon: LayoutDashboard, title: "经营数据看板", path: "/" }],
  },
  {
    label: "商品运营",
    items: [
      { icon: Package, title: "商品库管理", path: "/products" },
      { icon: ScanSearch, title: "自动选品", path: "/selection" },
      { icon: ChartNoAxesCombined, title: "自动比价", path: "/comparison" },
      { icon: ClipboardCheck, title: "人工审核", path: "/reviews" },
      { icon: Store, title: "自动上架", path: "/listing" },
    ],
  },
  {
    label: "交易与自动化",
    items: [
      { icon: Warehouse, title: "库存管理", path: "/inventory" },
      { icon: ShoppingBag, title: "订单管理", path: "/orders" },
      { icon: Bot, title: "影刀 RPA", path: "/rpa" },
    ],
  },
  {
    label: "AI 客服中心",
    items: [
      { icon: Headset, title: "AI 智能客服", path: "/support" },
      { icon: BookOpenText, title: "知识库管理", path: "/support/documents" },
    ],
  },
  {
    label: "系统治理",
    adminOnly: true,
    items: [
      { icon: FileClock, title: "审计日志", path: "/audit-logs" },
      { icon: Users, title: "用户与权限", path: "/admin" },
    ],
  },
]

export default function AppSidebar() {
  const { user } = useAuth()
  return (
    <Sidebar collapsible="icon">
      <SidebarHeader className="h-16 shrink-0 justify-center border-b px-4 py-0 group-data-[collapsible=icon]:items-center group-data-[collapsible=icon]:px-0">
        <Logo variant="responsive" className="text-[15px]" />
      </SidebarHeader>
      <SidebarContent>
        <nav aria-label="主导航" className="flex flex-col gap-2 py-2">
          {navigation
            .filter((group) => !group.adminOnly || user?.role === "admin")
            .map((group) => (
              <Main key={group.label} label={group.label} items={group.items} />
            ))}
        </nav>
      </SidebarContent>
      <SidebarFooter className="gap-1 border-t px-3 py-2">
        <SidebarAppearance />
        <User user={user} />
      </SidebarFooter>
    </Sidebar>
  )
}
