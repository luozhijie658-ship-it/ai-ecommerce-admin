import { Link } from "@tanstack/react-router"
import { CloudAlert } from "lucide-react"
import { Button } from "@/components/ui/button"

const ErrorComponent = () => {
  return (
    <main
      className="flex min-h-svh flex-col items-center justify-center gap-3 p-6 text-center"
      data-testid="error-component"
    >
      <CloudAlert
        aria-hidden="true"
        className="mb-2 size-14 rounded-xl bg-destructive/10 p-3 text-destructive"
      />
      <h1 className="text-2xl font-semibold">页面加载失败</h1>
      <p role="alert" className="mb-3 text-sm text-muted-foreground">
        请检查网络连接，或稍后重试。
      </p>
      <Button asChild>
        <Link to="/">返回首页</Link>
      </Button>
    </main>
  )
}

export default ErrorComponent
