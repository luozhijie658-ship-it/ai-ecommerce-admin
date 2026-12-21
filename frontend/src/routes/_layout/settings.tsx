import { createFileRoute } from "@tanstack/react-router"
import ChangePassword from "@/components/UserSettings/ChangePassword"
import DeleteAccount from "@/components/UserSettings/DeleteAccount"
import UserInformation from "@/components/UserSettings/UserInformation"
import { Card } from "@/components/ui/card"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import useAuth from "@/hooks/useAuth"
import { BRAND_NAME } from "@/lib/brand"

const tabsConfig = [
  { value: "my-profile", title: "个人资料", component: UserInformation },
  { value: "password", title: "修改密码", component: ChangePassword },
  { value: "danger-zone", title: "危险操作", component: DeleteAccount },
]

export const Route = createFileRoute("/_layout/settings")({
  component: UserSettings,
  head: () => ({ meta: [{ title: `个人设置 · ${BRAND_NAME}` }] }),
})

function UserSettings() {
  const { user: currentUser } = useAuth()
  if (!currentUser) {
    return null
  }

  const finalTabs = tabsConfig.filter(
    (tab) => tab.value !== "danger-zone" || currentUser.role === "operator",
  )

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">个人设置</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          管理个人资料与账号安全
        </p>
      </div>

      <Tabs key={currentUser.role} defaultValue="my-profile" className="gap-4">
        <TabsList aria-label="个人设置">
          {finalTabs.map((tab) => (
            <TabsTrigger key={tab.value} value={tab.value}>
              {tab.title}
            </TabsTrigger>
          ))}
        </TabsList>
        {finalTabs.map((tab) => (
          <TabsContent key={tab.value} value={tab.value}>
            <Card className="max-w-lg p-5 sm:p-6">
              <tab.component />
            </Card>
          </TabsContent>
        ))}
      </Tabs>
    </div>
  )
}
