import { Check, ChevronRight, Monitor, Moon, Sun } from "lucide-react"
import { useTheme } from "@/components/theme-provider"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebar,
} from "@/components/ui/sidebar"

const choices = {
  light: { label: "浅色", icon: Sun },
  dark: { label: "深色", icon: Moon },
  system: { label: "跟随系统", icon: Monitor },
}

function ThemeMenu({
  children,
  side,
}: {
  children: React.ReactNode
  side?: "right" | "top"
}) {
  const { setTheme, theme } = useTheme()
  return (
    <DropdownMenu modal={false}>
      <DropdownMenuTrigger asChild>{children}</DropdownMenuTrigger>
      <DropdownMenuContent
        align="end"
        side={side}
        className="min-w-40 data-[state=closed]:hidden"
      >
        {(["light", "dark", "system"] as const).map((value) => {
          const { label, icon: Icon } = choices[value]
          return (
            <DropdownMenuItem
              key={value}
              data-testid={`${value}-mode`}
              onSelect={() => setTheme(value)}
            >
              <Icon />
              {label}
              {theme === value && <Check className="ml-auto text-primary" />}
            </DropdownMenuItem>
          )
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export function SidebarAppearance() {
  const { isMobile } = useSidebar()
  const { theme } = useTheme()
  const Icon = choices[theme].icon
  return (
    <SidebarMenu>
      <SidebarMenuItem>
        <ThemeMenu side={isMobile ? "top" : "right"}>
          <SidebarMenuButton
            tooltip="外观主题"
            data-testid="theme-button"
            className="gap-3 px-3"
          >
            <Icon />
            <span>外观主题</span>
            <ChevronRight className="ml-auto text-muted-foreground group-data-[collapsible=icon]:hidden" />
          </SidebarMenuButton>
        </ThemeMenu>
      </SidebarMenuItem>
    </SidebarMenu>
  )
}

export function Appearance() {
  const { resolvedTheme } = useTheme()
  const Icon = choices[resolvedTheme].icon
  return (
    <ThemeMenu>
      <Button
        data-testid="theme-button"
        variant="outline"
        size="icon"
        aria-label="外观主题"
      >
        <Icon />
      </Button>
    </ThemeMenu>
  )
}
