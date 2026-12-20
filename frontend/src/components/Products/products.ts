import { type QueryClient, queryOptions } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { type ProductStatus, ProductsService } from "@/client"

export const statuses = {
  pending_review: {
    label: "待审核",
    color: "bg-amber-500/10 text-amber-800 dark:text-amber-300",
  },
  rejected: {
    label: "已驳回",
    action: "提交重审",
    color: "bg-rose-500/10 text-rose-700 dark:text-rose-300",
  },
  approved: {
    label: "已通过",
    action: "上架",
    color: "bg-sky-500/10 text-sky-700 dark:text-sky-300",
  },
  listed: {
    label: "已上架",
    action: "下架",
    color: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-300",
  },
  delisted: {
    label: "已下架",
    action: "提交审核",
    color: "bg-muted text-muted-foreground",
  },
} as const satisfies Record<
  ProductStatus,
  {
    label: string
    action?: string
    color: string
  }
>

export const productTime = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
})

export function productQuery(id: string) {
  return queryOptions({
    queryKey: ["products", "detail", id],
    queryFn: async ({ signal }) =>
      (await ProductsService.readProduct({ path: { id }, signal })).data,
  })
}

export function refreshProductLists(client: QueryClient) {
  client.invalidateQueries({ queryKey: ["products", "list"] })
  client.invalidateQueries({ queryKey: ["reviews"] })
  client.invalidateQueries({ queryKey: ["listing"] })
}

export function productError(error: unknown): string {
  if (isAxiosError(error)) {
    switch (error.response?.status) {
      case 401:
        return "登录已过期，请重新登录。"
      case 403:
        return "没有权限执行此操作"
      case 404:
        return "商品不存在或已被删除，请刷新列表。"
      case 409:
        if (error.response.data?.detail === "商品存在订单历史，不能删除")
          return "商品存在订单历史，不能删除。即使订单已取消，也需保留商品记录。"
        return typeof error.response.data?.detail === "string" &&
          /[\u4e00-\u9fff]/.test(error.response.data.detail)
          ? error.response.data.detail
          : "商品状态已变更，请确认最新状态后重试。"
      case 422:
        return "提交的信息有误，请检查商品字段、金额精度或筛选条件。"
    }
    if (!error.response) return "无法连接服务器，请检查网络后重试。"
  }
  return "请求失败，请稍后重试。"
}

export function imageGenerationError(error: unknown): string {
  if (isAxiosError(error) && error.response) {
    const { status, data } = error.response
    if (status === 422) return "请检查商品名称、类目和补充描述后重试。"
    if (status >= 500) {
      if (typeof data?.detail === "string" && data.detail) return data.detail
      return "商品图生成失败，请稍后重试。"
    }
  }
  return productError(error)
}
