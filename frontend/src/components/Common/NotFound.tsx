import { Link } from "@tanstack/react-router"
import { Button } from "@/components/ui/button"

const NotFound = () => {
  return (
    <main
      className="flex min-h-svh flex-col items-center justify-center gap-3 p-6 text-center"
      data-testid="not-found"
    >
      <span className="mb-2 text-7xl font-bold tracking-tight text-primary">
        404
      </span>
      <h1 className="text-2xl font-semibold">找不到此页面</h1>
      <p className="mb-3 text-sm text-muted-foreground">
        请检查访问地址，或返回首页继续操作。
      </p>
      <Button asChild>
        <Link to="/">返回首页</Link>
      </Button>
    </main>
  )
}

export default NotFound
