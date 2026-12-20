import { RpaService, type app__rpa__Summary as Summary } from "@/client"

export const scenarios = {
  listing_form: "自动填表上架",
  report_export: "报表导出",
} satisfies Record<Summary["scenario"], string>

export const providers = {
  mock: "模拟",
  yingdao: "影刀",
} satisfies Record<Summary["provider"], string>

export const statuses = {
  queued: "排队中",
  dispatched: "已派发",
  running: "执行中",
  succeeded: "成功",
  failed: "失败",
} satisfies Record<Summary["status"], string>

export function active({ status }: Summary) {
  return status !== "succeeded" && status !== "failed"
}

export async function downloadReport(id: string) {
  // Keep authentication on the generated task endpoint. The response is a stream.
  const { data, headers } = await RpaService.downloadTask({
    path: { task_id: id },
    responseType: "blob",
  })
  if (!(data instanceof Blob)) throw new Error("无效的报表文件")
  const type = data.type.split(";")[0]
  const extension =
    type === "text/csv"
      ? "csv"
      : type ===
          "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ? "xlsx"
        : undefined
  if (!extension) throw new Error("不支持的报表格式")
  const link = document.createElement("a")
  // Cross-origin deployments may not expose Content-Disposition.
  const filename = /filename="(sales-[0-9a-f]+-\d+\.(?:csv|xlsx))"/i.exec(
    String(headers["content-disposition"] ?? ""),
  )?.[1]
  link.download = filename ?? `sales-${id}.${extension}`
  link.href = URL.createObjectURL(data)
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
