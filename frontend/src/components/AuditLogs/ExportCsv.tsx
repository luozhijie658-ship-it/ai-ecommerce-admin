import { useQuery, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { Download } from "lucide-react"
import { useCallback, useEffect, useRef } from "react"
import { AuditLogsService, type auditLogsExportAuditLogsData } from "@/client"
import { automationError } from "@/components/Automation/common"
import { Button } from "@/components/ui/button"
import { currentUserQuery } from "@/lib/session"

export type AuditFilters = NonNullable<auditLogsExportAuditLogsData["query"]>

async function requestCsv(query: AuditFilters, signal: AbortSignal) {
  try {
    const response = await AuditLogsService.exportAuditLogs({
      query,
      signal,
      responseType: "blob",
    })
    if (
      response.status !== 200 ||
      !(response.data instanceof Blob) ||
      !response.data.size ||
      response.data.type.split(";")[0] !== "text/csv"
    ) {
      throw new Error("未收到有效的 CSV 文件，请重试。")
    }
    return response
  } catch (error) {
    // Axios returns error bodies as blobs too. Preserve the HTTP status for /me checks.
    if (isAxiosError(error) && error.response?.data instanceof Blob) {
      const body = error.response.data
      if (body.type.includes("json")) {
        try {
          error.response.data = JSON.parse(await body.text())
        } catch {
          // Keep the original HTTP error if the response was interrupted.
        }
      }
    }
    throw error
  }
}

function exportError(error: Error) {
  if (!isAxiosError(error)) return "未收到有效的 CSV 文件，请重试。"
  const { status, data } = error.response ?? {}
  if ((status === 503 || status === 422) && typeof data?.detail === "string") {
    return data.detail
  }
  return automationError(error)
}

export function ExportCsv({
  userId,
  filters,
  disabled,
}: {
  userId: string
  filters: AuditFilters
  disabled: boolean
}) {
  const client = useQueryClient()
  const objectUrl = useRef<string | null>(null)
  const releaseUrl = useCallback(() => {
    if (objectUrl.current) URL.revokeObjectURL(objectUrl.current)
    objectUrl.current = null
  }, [])
  useEffect(() => releaseUrl, [releaseUrl])

  // Only refetch on click. A disabled query still participates in session cancellation.
  const download = useQuery({
    queryKey: ["audit-logs", userId, "export", filters],
    enabled: false,
    retry: false,
    gcTime: 0,
    networkMode: "always",
    queryFn: async ({ signal }) => {
      const { data, headers } = await requestCsv(filters, signal)
      const session = client.getQueryState(currentUserQuery.queryKey)
      if (
        signal.aborted ||
        session?.status !== "success" ||
        session.fetchStatus !== "idle" ||
        session.data?.id !== userId ||
        session.data.role !== "admin"
      )
        return false

      const filename = /filename="(audit-logs-\d{8}T\d{6}Z\.csv)"/i.exec(
        String(headers["content-disposition"] ?? ""),
      )?.[1]
      // Cross-origin development servers may not expose Content-Disposition.
      const timestamp = new Date().toISOString().replace(/[-:]|\.\d{3}/g, "")
      const link = document.createElement("a")
      link.download = filename ?? `audit-logs-${timestamp}.csv`
      releaseUrl()
      const url = URL.createObjectURL(data)
      objectUrl.current = url
      link.href = url
      link.click()
      setTimeout(() => {
        if (objectUrl.current === url) releaseUrl()
      }, 1000)
      return true
    },
  })

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-3">
        <span className="text-sm text-muted-foreground">全部匹配项</span>
        <Button
          disabled={disabled || download.isFetching}
          onClick={() => download.refetch({ cancelRefetch: false })}
        >
          <Download />
          {download.isFetching ? "正在导出…" : "导出 CSV"}
        </Button>
      </div>
      {download.isError && !download.isFetching && (
        <p role="alert" className="text-sm text-destructive">
          {exportError(download.error)}
        </p>
      )}
    </div>
  )
}
