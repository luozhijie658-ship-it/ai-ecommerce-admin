import DeleteConfirmation from "./DeleteConfirmation"

const DeleteAccount = () => {
  return (
    <div className="max-w-md">
      <h2 className="text-lg font-semibold text-destructive">删除账号</h2>
      <p className="mt-1 text-sm text-muted-foreground">
        账号和个人条目将被永久删除，团队共享的商品会保留。
      </p>
      <DeleteConfirmation />
    </div>
  )
}

export default DeleteAccount
