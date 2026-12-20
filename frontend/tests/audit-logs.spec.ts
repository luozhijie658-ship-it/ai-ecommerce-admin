import { readFile } from "node:fs/promises"
import { expect, type Page } from "@playwright/test"
import { type AuditLogsPublic, LoginService, UsersService } from "../src/client"
import { button, test } from "./utils/automation"
import { createUser } from "./utils/privateApi"
import { logInUser, logOutUser } from "./utils/user"

test.skip(
  process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
  "Audit events are permanent and require a disposable database",
)

const listPath = "/api/v1/audit-logs"
const exportPath = `${listPath}/export`
const menu = (page: Page) => page.getByRole("link", { name: "审计日志" })
const waitForGet = (page: Page, path = listPath) =>
  page.waitForResponse(
    (r) => r.request().method() === "GET" && new URL(r.url()).pathname === path,
  )

test("Admin filters audit history, inspects details and exports every matching page in descending order", async ({
  api,
  page,
}) => {
  test.setTimeout(60_000)
  const email = `audit+${crypto.randomUUID()}@example.com`
  const password = crypto.randomUUID()
  const { id } = await createUser({ email, password })
  try {
    // Generate a stable set of events without depending on the suite's run order.
    const { data } = await LoginService.loginAccessToken({
      baseURL: api.baseURL,
      body: { username: email, password },
    })
    for (let i = 0; i < 101; i++) {
      await UsersService.updateUserMe({
        baseURL: api.baseURL,
        auth: data.access_token,
        body: { full_name: `审计测试 ${i}` },
      })
    }
    await page.goto("/")
    await menu(page).click()
    await expect(page).toHaveURL("/audit-logs")
    await expect(page.getByRole("heading", { name: "审计日志" })).toBeVisible()
    const filters = {
      action: "user.update",
      resource_type: "user",
      actor_email: email,
      start_date: "2020-01-01",
      end_date: "2099-01-01",
      keyword: id,
    }
    const action = page.getByRole("combobox", { name: "动作" })
    const resource = page.getByRole("combobox", { name: "资源类型" })
    const keyword = page.getByLabel("关键词")
    const actor = page.getByLabel("操作者邮箱")
    const start = page.getByLabel("开始日期")
    const end = page.getByLabel("结束日期")
    const download = button(page, "导出 CSV")
    await action.selectOption(filters.action)
    await resource.selectOption(filters.resource_type)
    await actor.fill(email)
    await keyword.fill(id)
    await start.fill(filters.start_date)
    await expect(download).toBeDisabled()
    await expect(page.getByText(/查询或重置/)).toBeVisible()
    await end.fill("2019-12-31")
    await expect(button(page, "查询")).toBeDisabled()
    await expect(page.getByText("开始日期不能晚于结束日期")).toBeVisible()
    await end.fill(filters.end_date)

    const query = waitForGet(page)
    await button(page, "查询").click()
    const response = await query
    expect(Object.fromEntries(new URL(response.url()).searchParams)).toEqual({
      ...filters,
      skip: "0",
      limit: "20",
    })
    const first: AuditLogsPublic = await response.json()
    expect(first.count).toBe(101)
    const details = button(page, "详情")
    await expect(details).toHaveCount(20)
    await expect(page.getByText("1 / 6", { exact: true })).toBeVisible()
    await details.first().click()
    const dialog = page.getByRole("dialog")
    for (const value of [
      first.data[0].id,
      id,
      email,
      "changed_fields",
      "full_name",
    ])
      await expect(dialog).toContainText(value)
    await page.keyboard.press("Escape")
    await expect(dialog).toBeHidden()
    await expect(details.first()).toBeFocused()

    await button(page, "下一页").click()
    await expect(page.getByText("2 / 6", { exact: true })).toBeVisible()
    const resized = waitForGet(page)
    await page.getByRole("combobox", { name: "每页" }).selectOption("100")
    const full: AuditLogsPublic = await (await resized).json()
    await expect(details).toHaveCount(100)
    await expect(page.getByText("1 / 2", { exact: true })).toBeVisible()
    const last = waitForGet(page)
    await button(page, "下一页").click()
    const tail: AuditLogsPublic = await (await last).json()
    await expect(details).toHaveCount(1)
    await expect(button(page, "下一页")).toBeDisabled()
    const rows = [...full.data, ...tail.data]
    expect(new Set(rows.map((row) => row.id)).size).toBe(101)
    for (let i = 1; i < rows.length; i++) {
      const a = rows[i - 1]
      const b = rows[i]
      expect(Date.parse(a.created_at)).toBeGreaterThanOrEqual(
        Date.parse(b.created_at),
      )
      if (a.created_at === b.created_at) expect(a.id > b.id).toBe(true)
    }

    const attachment = page.waitForEvent("download")
    const exported = waitForGet(page, exportPath)
    await download.click()
    const csv = await exported
    expect(Object.fromEntries(new URL(csv.url()).searchParams)).toEqual(filters)
    expect(csv.headers()["content-type"]).toContain("text/csv")
    const file = await attachment
    expect(file.suggestedFilename()).toMatch(/\.csv$/)
    const text = await readFile(await file.path(), "utf8")
    const [header, ...lines] = text.trimEnd().split("\r\n")
    expect(header).toBe(
      "\uFEFFid,actor_id,actor_email,actor_role,action,resource_type,resource_id,summary,detail_json,ip_address,created_at",
    )
    expect(lines.map((line) => line.split('"')[1])).toEqual(
      rows.map((row) => row.id),
    )
    expect(text).toContain("更新账号资料")

    await keyword.fill(crypto.randomUUID())
    await button(page, "查询").click()
    await expect(page.getByText("暂无符合条件的审计日志")).toBeVisible()
    await button(page, "重置").click()
    for (const input of [actor, start, end, keyword])
      await expect(input).toHaveValue("")
    await expect(details.first()).toBeVisible()
    await expect(button(page, "上一页")).toBeDisabled()
  } finally {
    await UsersService.deleteUser({ ...api, path: { user_id: id } })
  }
})

test("Operator sees no audit menu and is redirected with a denial before fetching logs", async ({
  operator,
}) => {
  const calls: string[] = []
  operator.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith(listPath)) calls.push(r.url())
  })
  await expect(menu(operator)).toHaveCount(0)
  await operator.goto("/audit-logs")
  await expect(operator).toHaveURL("/")
  await expect(operator.getByText("没有权限查看审计日志")).toBeVisible()
  await expect(
    operator.getByRole("heading", { name: "经营数据看板" }),
  ).toBeVisible()
  await expect(menu(operator)).toHaveCount(0)
  expect(calls).toEqual([])
})

test("Audit list retries on demand and rejects JSON errors and HTML downloads", async ({
  page,
}) => {
  const detail = "审计服务暂不可用，请稍后重试"
  const failure = { status: 503, json: { detail } }
  const downloads: string[] = []
  page.on("download", (file) => downloads.push(file.suggestedFilename()))
  const isList = (url: URL) => url.pathname === listPath
  await page.route(isList, (route) => route.fulfill(failure))
  await page.goto("/audit-logs")
  await expect(button(page, "重试")).toBeVisible()
  await page.unroute(isList)
  await button(page, "重试").click()
  await expect(button(page, "详情").first()).toBeVisible()
  let attempts = 0
  await page.route(
    (url) => url.pathname === exportPath,
    (route) =>
      route.fulfill(
        ++attempts === 1
          ? failure
          : { contentType: "text/html", body: "<html/>" },
      ),
  )
  await button(page, "导出 CSV").click()
  await expect(page.getByText(detail).first()).toBeVisible()
  await button(page, "导出 CSV").click()
  await expect(page.getByText(/未收到有效的 CSV 文件/)).toBeVisible()
  expect(attempts).toBe(2)
  expect(downloads).toEqual([])
})

test("A newly demoted administrator cannot download or keep the audit table", async ({
  api,
  page,
}) => {
  const email = `reviewer+${crypto.randomUUID()}@example.com`
  const password = crypto.randomUUID()
  const { data: user } = await UsersService.createUser({
    ...api,
    body: { email, password, role: "admin" },
  })
  const path = { user_id: user.id }
  try {
    await page.goto("/")
    await logOutUser(page)
    await logInUser(page, email, password)
    await menu(page).click()
    await expect(button(page, "详情").first()).toBeVisible()
    await UsersService.updateUser({ ...api, path, body: { role: "operator" } })
    const denied = waitForGet(page, exportPath)
    const downloads: string[] = []
    page.on("download", (file) => downloads.push(file.suggestedFilename()))
    await button(page, "导出 CSV").click()
    expect((await denied).status()).toBe(403)
    await expect(page).toHaveURL("/")
    await expect(menu(page)).toHaveCount(0)
    await expect(button(page, "详情")).toHaveCount(0)
    expect(downloads).toEqual([])
  } finally {
    await UsersService.deleteUser({ ...api, path })
  }
})

test("A failed permission recheck hides the audit history until a successful retry", async ({
  page,
}) => {
  await page.goto("/audit-logs")
  const table = page.getByRole("table", { name: "审计日志列表" })
  await expect(table).toBeVisible()
  let finish!: () => void
  const pending = new Promise<void>((resolve) => {
    finish = resolve
  })
  await page.route(
    "**/api/v1/users/me",
    async (route) => {
      await pending
      await route.fulfill({ status: 503, json: { detail: "unavailable" } })
    },
    { times: 1 },
  )
  await page.route(
    (url) => url.pathname === listPath,
    (route) => route.fulfill({ status: 403, json: { detail: "Forbidden" } }),
    { times: 1 },
  )
  try {
    await button(page, "查询").click()
    await expect(page.getByText("正在核实账号权限…")).toBeVisible()
    await expect(table).toHaveCount(0)
    await expect(button(page, "导出 CSV")).toHaveCount(0)
  } finally {
    finish()
  }
  await expect(button(page, "重试")).toBeVisible()
  await expect(table).toHaveCount(0)
  await button(page, "重试").click()
  await expect(table).toBeVisible()
  await expect(button(page, "导出 CSV")).toBeEnabled()
})

test("Switching to an operator cancels an in-flight export before its response arrives", async ({
  page,
  api,
}) => {
  const email = `next+${crypto.randomUUID()}@example.com`
  const password = crypto.randomUUID()
  const { id } = await createUser({ email, password })
  let release!: () => void
  const hold = new Promise<void>((resolve) => {
    release = resolve
  })
  const downloads: string[] = []
  page.on("download", (file) => downloads.push(file.suggestedFilename()))
  try {
    await page.route(
      (url) => url.pathname === exportPath,
      async (route) => {
        await hold
        await route.fulfill({ contentType: "text/csv", body: "id\r\n123\r\n" })
      },
    )
    await page.goto("/audit-logs")
    const sent = page.waitForRequest(
      (r) => new URL(r.url()).pathname === exportPath,
    )
    await button(page, "导出 CSV").click()
    const request = await sent
    await expect(page.getByRole("button", { name: /正在导出/ })).toBeDisabled()
    await logOutUser(page)
    // Stay in the same document so navigation cannot mask a missed cancellation.
    await page.getByTestId("email-input").fill(email)
    await page.getByTestId("password-input").fill(password)
    await button(page, "Log In").click()
    await expect(
      page.getByRole("heading", { name: "经营数据看板" }),
    ).toBeVisible()
    release()
    await expect.poll(() => request.failure()).not.toBeNull()
    await expect(menu(page)).toHaveCount(0)
    await expect(page.getByRole("table", { name: "审计日志列表" })).toHaveCount(
      0,
    )
    expect(downloads).toEqual([])
  } finally {
    release()
    await UsersService.deleteUser({ ...api, path: { user_id: id } })
  }
})
