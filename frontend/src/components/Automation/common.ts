import { isAxiosError } from "axios"
import { toast } from "sonner"
import type { QuotePublic, TaskPublic } from "@/client"

export const platforms = {
  taobao: "淘宝",
  pinduoduo: "拼多多",
  jd: "京东",
  "1688": "1688",
} as const satisfies Record<QuotePublic["platform"], string>

export const providers = {
  mock: "模拟",
  real: "真实",
} as const satisfies Record<TaskPublic["provider"], string>
export const quoteStates = {
  ok: "正常",
  anomaly: "异常",
  failed: "失败",
} as const satisfies Record<QuotePublic["state"], string>

export const taskBadgeVariants = {
  queued: "warning",
  dispatched: "info",
  running: "default",
  succeeded: "success",
  failed: "destructive",
} as const

const dateTime = new Intl.DateTimeFormat("zh-CN", {
  dateStyle: "short",
  timeStyle: "medium",
  hour12: false,
})

export function time(value: string | null | undefined) {
  return value ? dateTime.format(new Date(value)) : "—"
}

export function money(value: string | null | undefined) {
  return value == null ? "—" : `¥${value}`
}

export function automationError(error: unknown) {
  if (isAxiosError(error)) {
    if (!error.response) return "无法连接服务器，请检查网络后重试。"
    const { status, data } = error.response
    if (status === 401) return "登录已过期，请重新登录。"
    if (status === 403) return "没有权限执行此操作。"
    if (status === 422) return "提交的信息有误，请检查字段及筛选条件。"
    if (status === 404 || status === 409) {
      if (typeof data?.detail === "string") return data.detail
      return "数据已变更，请刷新后重试。"
    }
  }
  return "请求失败，请稍后重试。"
}

export function showError(error: unknown) {
  // 403 triggers a role check and its own message in the session handler.
  if (isAxiosError(error) && error.response?.status === 403) return
  toast.error(automationError(error))
}
