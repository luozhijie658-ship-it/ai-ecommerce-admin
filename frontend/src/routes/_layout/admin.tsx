import { useQuery } from "@tanstack/react-query"
import { createFileRoute, Navigate, redirect } from "@tanstack/react-router"

import { UsersService } from "@/client"
import AddUser from "@/components/Admin/AddUser"
import { columns, type UserTableData } from "@/components/Admin/columns"
import { DataTable } from "@/components/Common/DataTable"
import PendingUsers from "@/components/Pending/PendingUsers"
import { Button } from "@/components/ui/button"
import useAuth from "@/hooks/useAuth"

export const Route = createFileRoute("/_layout/admin")({
  component: Admin,
  beforeLoad: ({ context }) => {
    if (context.user.role !== "admin") {
      throw redirect({
        to: "/",
      })
    }
  },
  head: () => ({
    meta: [
      {
        title: "Admin - FastAPI Template",
      },
    ],
  }),
})

function UsersTable({ currentUserId }: { currentUserId: string }) {
  const users = useQuery({
    queryKey: ["users"],
    queryFn: async ({ signal }) =>
      (await UsersService.readUsers({ query: { skip: 0, limit: 100 }, signal }))
        .data,
  })
  if (users.isPending) return <PendingUsers />
  if (users.isError) {
    return (
      <div role="alert" className="flex items-center gap-3">
        Unable to load users.
        <Button variant="outline" onClick={() => users.refetch()}>
          Retry
        </Button>
      </div>
    )
  }

  const tableData: UserTableData[] = users.data.data.map((user) => ({
    ...user,
    isCurrentUser: currentUserId === user.id,
  }))

  return <DataTable columns={columns} data={tableData} />
}

function Admin() {
  const { user } = useAuth()
  if (user?.role !== "admin") return <Navigate to="/" replace />

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Users</h1>
          <p className="text-muted-foreground">
            Manage user accounts and permissions
          </p>
        </div>
        <AddUser />
      </div>
      <UsersTable currentUserId={user.id} />
    </div>
  )
}
