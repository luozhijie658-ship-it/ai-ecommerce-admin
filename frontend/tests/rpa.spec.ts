import { readFile } from "node:fs/promises"
import { expect, type Page } from "@playwright/test"
import {
  type IssuedToken,
  ProductsService,
  RpaService,
  type app__rpa__Summary as Summary,
} from "../src/client"
import { approveProduct, button, test } from "./utils/automation"

const taskRow = (page: Page, id: string) =>
  page.getByRole("row").filter({ hasText: id })

async function choose(page: Page, label: string, value: string) {
  await page.getByRole("combobox", { name: label }).click()
  await page.getByRole("option", { name: value, exact: true }).click()
}

async function submitTask(page: Page, provider: Summary["provider"] = "mock") {
  const posted = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/rpa/tasks"),
  )
  await button(page, "提交任务").click()
  const response = await posted
  expect(response.status()).toBe(202)
  expect(response.request().headers()["idempotency-key"]).toMatch(
    /^[\da-f-]{36}$/i,
  )
  const task: Summary = await response.json()
  expect(task).toMatchObject({
    status: "queued",
    provider,
    attempt_no: 1,
  })
  return { task, body: response.request().postDataJSON() }
}

test("Operator submits an approved product, retries the failed RPA form and reads both attempts", async ({
  api,
  operator,
  page,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1" ||
      process.env.PLAYWRIGHT_RPA_FAILURE !== "1",
    "Requires the isolated RPA worker with a first-attempt rejection",
  )
  test.setTimeout(60_000)
  const name = `E2E影刀重试-${crypto.randomUUID().slice(0, 8)}`
  const { data: product } = await ProductsService.createProduct({
    ...api,
    body: {
      name,
      category: "杯具",
      source_platform: "1688",
      cost_price: "12.50",
      sale_price: "29.90",
    },
  })
  await approveProduct(page, product.id)
  await operator.goto("/")
  await operator.getByRole("link", { name: "影刀 RPA" }).click()
  await expect(
    operator.getByRole("heading", { name: "影刀 RPA" }),
  ).toBeVisible()
  await expect(operator.getByRole("tab", { name: "Token 管理" })).toHaveCount(0)
  await operator.getByRole("tab", { name: "创建任务" }).click()
  await expect(button(operator, "提交任务")).toBeDisabled()
  await operator.getByLabel("搜索商品名称").fill(name)
  await button(operator, "搜索").click()
  await operator.getByRole("checkbox", { name: `选择${name}` }).check()
  const { task, body } = await submitTask(operator)
  expect(task.scenario).toBe("listing_form")
  expect(body.payload).toEqual({
    schema_version: 1,
    platform: "jd",
    products: [
      {
        product_id: product.id,
        product_version: product.version + 1,
        name,
        category: product.category,
        image_url: null,
        sale_price: product.sale_price,
      },
    ],
  })
  const row = taskRow(operator, task.id)
  await expect(row).toContainText("RPA_FORM_VALIDATION_FAILED", {
    timeout: 15_000,
  })
  await expect(row).toContainText("填表字段校验失败")
  const retried = operator.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith(`/rpa/tasks/${task.id}/retry`),
  )
  await button(row, "重试").click()
  const response = await retried
  expect(response.status()).toBe(202)
  expect(response.request().postDataJSON()).toEqual({ failed_attempt_no: 1 })
  expect(await response.json()).toMatchObject({
    task_id: task.id,
    attempt_no: 2,
    status: "queued",
  })
  await expect(row).toContainText("已提交 1 件商品", { timeout: 15_000 })
  await expect(row).toContainText("第 2 次")
  await expect(button(row, "重试")).toHaveCount(0)
  await expect(button(row, "下载报表")).toHaveCount(0)
  await button(row, "执行日志").click()
  const dialog = operator.getByRole("dialog")
  await expect(dialog).toContainText(name)
  const attempts = dialog.getByRole("listitem")
  await expect(attempts).toHaveCount(2)
  await expect(attempts.first()).toContainText("第 2 次执行")
  await expect(attempts.first()).toContainText("成功")
  await expect(attempts.last()).toContainText("RPA_FORM_VALIDATION_FAILED")
})

test("Explicit Yingdao without configuration shows a warning and a retryable failure", async ({
  operator,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Requires an isolated mock worker without a Yingdao client",
  )
  await operator.goto("/rpa")
  await operator.getByRole("tab", { name: "创建任务" }).click()
  await choose(operator, "任务类型", "报表导出")
  const warning = operator.getByText(/请确认已配置影刀客户端地址/)
  await expect(warning).toBeHidden()
  await choose(operator, "执行方式", "影刀")
  await expect(warning).toBeVisible()
  await expect(warning).toContainText("不会自动切换为模拟执行")
  const { task, body } = await submitTask(operator, "yingdao")
  expect(body.provider).toBe("yingdao")
  const row = taskRow(operator, task.id)
  await expect(row).toContainText("RPA_CONFIG_MISSING", { timeout: 15_000 })
  await expect(row).toContainText("影刀客户端地址或签名令牌未配置")
  await expect(button(row, "重试")).toBeEnabled()
  await expect(button(row, "下载报表")).toHaveCount(0)
  await button(row, "执行日志").click()
  const attempt = operator.getByRole("dialog").getByRole("listitem")
  await expect(attempt).toContainText("失败")
  await expect(attempt).toContainText("RPA_CONFIG_MISSING")
})

test("Admin and operator download authenticated sales reports in CSV and Excel", async ({
  page,
  operator,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Requires an isolated mock RPA worker",
  )
  test.setTimeout(60_000)
  for (const [user, format] of [
    [page, "csv"],
    [operator, "xlsx"],
  ] as const) {
    await user.goto("/rpa")
    await user.getByRole("tab", { name: "创建任务" }).click()
    await choose(user, "任务类型", "报表导出")
    if (format === "xlsx") await choose(user, "文件格式", "Excel（XLSX）")
    await user.getByLabel("开始日期", { exact: true }).fill("2026-12-20")
    const end = user.getByLabel("结束日期", { exact: true })
    await end.fill("2026-12-01")
    await expect(button(user, "提交任务")).toBeDisabled()
    await end.fill("2026-12-20")
    const { task, body } = await submitTask(user)
    expect(task.scenario).toBe("report_export")
    expect(body.payload).toEqual({
      report_type: "sales",
      format,
      filters: { from: "2026-12-20", to: "2026-12-20" },
    })
    const row = taskRow(user, task.id)
    await expect(row).toContainText("成功", { timeout: 15_000 })
    const response = user.waitForResponse(
      (r) =>
        r.request().method() === "GET" &&
        r.url().endsWith(`/rpa/tasks/${task.id}/download`),
    )
    const event = user.waitForEvent("download")
    await button(row, "下载报表").click()
    expect((await response).status()).toBe(200)
    const download = await event
    try {
      expect(download.suggestedFilename()).toMatch(new RegExp(`\\.${format}$`))
      const file = await readFile(await download.path())
      if (format === "csv") {
        const csv = file.toString("utf8")
        expect(csv).toContain("UTC date,Paid orders,Sales amount")
        expect(csv).toContain("2026-12-20,1,29.90")
        expect(csv).not.toContain("2026-12-01")
      } else {
        expect(file.readUInt32LE(0)).toBe(0x04034b50)
        expect(file.includes("xl/worksheets/sheet1.xml")).toBe(true)
      }
    } finally {
      await download.delete()
    }
  }
})

test("RPA polling follows dispatch and execution, then stops at terminal states", async ({
  page,
}) => {
  const task: Summary = {
    id: crypto.randomUUID(),
    scenario: "report_export",
    provider: "mock",
    status: "queued",
    attempt_no: 1,
    max_retries: 2,
    created_at: new Date().toISOString(),
    dispatched_at: null,
    started_at: null,
    finished_at: null,
    lease_until: null,
    duration_ms: null,
    result: null,
    error_code: null,
    error_detail: null,
  }
  const exhausted: Summary = {
    ...task,
    id: crypto.randomUUID(),
    status: "failed",
    attempt_no: 3,
    error_code: "RPA_LEASE_TIMEOUT",
    error_detail: "执行租约超时",
  }
  let reads = 0
  await page.clock.install()
  await page.route(
    (url) => url.pathname.endsWith("/rpa/tasks"),
    (route) => {
      reads++
      return route.fulfill({ json: { data: [task, exhausted], count: 2 } })
    },
  )
  await page.goto("/rpa")
  const row = taskRow(page, task.id)
  await expect(row).toContainText("排队中")
  await expect(taskRow(page, exhausted.id)).toContainText("已达重试上限")
  await expect(button(page, "重试")).toHaveCount(0)
  for (const [status, label] of [
    ["dispatched", "已派发"],
    ["running", "执行中"],
    ["succeeded", "成功"],
  ] as const) {
    await expect(button(row, "下载报表")).toHaveCount(0)
    task.status = status
    await page.clock.fastForward(2000)
    await expect(row).toContainText(label)
  }
  await expect(button(row, "下载报表")).toBeVisible()
  const finished = reads
  await page.clock.fastForward(9000)
  await expect(row).toContainText("成功")
  expect(reads).toBe(finished)
})

test("Only admins manage RPA tokens and each plaintext is shown once", async ({
  api,
  page,
  operator,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Requires a disposable RPA token store",
  )
  let operatorReads = 0
  operator.on("request", (request) => {
    if (new URL(request.url()).pathname.endsWith("/rpa/tokens")) operatorReads++
  })
  await operator.goto("/rpa")
  await expect(operator.getByRole("tab", { name: "创建任务" })).toBeVisible()
  await expect(operator.getByRole("tab", { name: "Token 管理" })).toHaveCount(0)
  expect(operatorReads).toBe(0)

  await page.goto("/rpa")
  const tab = page.getByRole("tab", { name: "Token 管理" })
  await tab.click()
  const dialog = page.getByRole("dialog")
  const submit = async (mode: "创建" | "轮换") => {
    const result = page.waitForResponse(
      (r) => r.request().method() === "POST" && r.url().endsWith("/rpa/tokens"),
    )
    await button(dialog, `确认${mode}`).click()
    const response = await result
    expect(response.status()).toBe(201)
    const issued: IssuedToken = await response.json()
    await expect(dialog).toContainText("明文仅展示一次")
    await expect(dialog.locator("code")).toHaveText(issued.token)
    await button(dialog, "已保存，关闭").click()
    await expect(dialog).toBeHidden()
    await expect(page.locator("body")).not.toContainText(issued.token)
    return issued
  }
  await button(page, "创建 Token").click()
  await dialog.getByRole("checkbox", { name: "提交回执" }).uncheck()
  await dialog.getByLabel(/过期时间/).fill("2000-01-01T00:00")
  await expect(button(dialog, "确认创建")).toBeDisabled()
  await dialog.getByLabel(/过期时间/).fill("2099-01-01T00:00")
  const original = await submit("创建")
  expect(original.scopes).toEqual(["pull"])
  expect(original.expires_at).toBeTruthy()
  const row = taskRow(page, original.token_id)
  await button(row, "轮换").click()
  await dialog.getByRole("checkbox", { name: "提交回执" }).check()
  const rotated = await submit("轮换")
  expect(rotated.scopes).toEqual(["pull", "callback"])
  expect(rotated.token !== original.token).toBe(true)
  await expect(row).toContainText("已撤销")
  const current = taskRow(page, rotated.token_id)
  await button(current, "撤销").click()
  await button(dialog, "确认撤销").click()
  await expect(current).toContainText("已撤销")
  await page.reload()
  await tab.click()
  await expect(current).toContainText("已撤销")
  await expect(button(current, "轮换")).toHaveCount(0)
  await expect(page.locator("body")).not.toContainText(rotated.token)
  const { data } = await RpaService.listTokens(api)
  expect(data.data.every((item) => !("token" in item))).toBe(true)
})

test("A rejected token operation rechecks the role and returns the operator to tasks", async ({
  page,
}) => {
  let admin = true
  let reads = 0
  const user = { id: crypto.randomUUID(), email: "rpa-role@example.com" }
  await page.route("**/api/v1/users/me", (route) =>
    route.fulfill({
      json: { ...user, role: admin ? "admin" : "operator" },
    }),
  )
  await page.route(
    (url) => url.pathname.endsWith("/rpa/tokens"),
    (route) => {
      if (route.request().method() === "POST") {
        admin = false
        return route.fulfill({ status: 403, json: { detail: "Forbidden" } })
      }
      reads++
      return route.fulfill({ json: { data: [], count: 0 } })
    },
  )
  await page.route(
    (url) => url.pathname.endsWith("/rpa/tasks"),
    (route) => route.fulfill({ json: { data: [], count: 0 } }),
  )
  await page.goto("/rpa")
  const tab = page.getByRole("tab", { name: "Token 管理" })
  await tab.click()
  await expect(page.getByText("尚未创建 RPA Token")).toBeVisible()
  await button(page, "创建 Token").click()
  await button(page.getByRole("dialog"), "确认创建").click()
  await expect(page.getByText("没有权限执行此操作")).toBeVisible()
  await expect(page.getByRole("dialog")).toHaveCount(0)
  await expect(tab).toHaveCount(0)
  await expect(page.getByRole("tab", { name: "任务列表" })).toHaveAttribute(
    "aria-selected",
    "true",
  )
  await expect(page).toHaveURL("/rpa")
  expect(reads).toBe(1)
})
