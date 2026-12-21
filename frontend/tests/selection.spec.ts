import { expect, type Page } from "@playwright/test"
import type { CandidatePublic, SelectionRunPublic } from "../src/client"
import { approveProduct, button, test } from "./utils/automation"

async function openProduct(page: Page, name: string) {
  await page.goto("/products")
  await page.getByLabel("商品名称", { exact: true }).fill(name)
  await button(page, "搜索").click()
  return page.getByRole("row").filter({ has: button(page, name) })
}

test("Admins configure selection and operators run, import and list a reviewed product", async ({
  page,
  operator,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Selection tasks and candidates require a disposable database and a mock worker",
  )
  test.setTimeout(60_000)
  const name = `杯具热销榜 ${crypto.randomUUID().slice(0, 8)}`
  const product = "白瓷马克杯"
  const form = page.getByRole("dialog")
  await page.goto("/")
  await page.getByRole("link", { name: "自动选品" }).click()
  await button(page, "新建任务").click()
  await form.getByLabel("任务名称").fill(name)
  await form.getByLabel("执行间隔").fill("60")
  await button(form, "保存").click()
  const task = page.getByRole("row").filter({ hasText: name })
  await button(task, "编辑").click()
  await expect(form.getByLabel("执行间隔")).toHaveValue("60")
  await form.getByLabel("执行间隔").clear()
  await form.getByLabel("类目").fill("杯具")
  await form.getByLabel("抓取上限").fill("2")
  await button(form, "保存").click()
  await expect(task).toContainText("仅手动")
  await button(task, "停用").click()
  await expect(task).toContainText("已停用")
  await expect(button(task, "手动执行")).toBeDisabled()
  await button(task, "启用").click()
  await expect(task).toContainText("已启用")
  await expect(button(task, "手动执行")).toBeEnabled()

  await operator.goto("/selection")
  const row = operator.getByRole("row").filter({ hasText: name })
  await expect(button(row, "手动执行")).toBeEnabled()
  await expect(button(operator, "新建任务")).toHaveCount(0)
  await expect(row.getByRole("button", { name: /编辑|停用|启用/ })).toHaveCount(
    0,
  )
  const queued = operator.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      /\/selection\/tasks\/[^/]+\/runs$/.test(r.url()),
  )
  const finished = operator.waitForResponse(
    async (r) =>
      r.request().method() === "GET" &&
      /\/selection\/runs\/[^/]+$/.test(r.url()) &&
      (await r.json()).status === "succeeded",
  )
  await button(row, "手动执行").click()
  const response = await queued
  expect(response.status()).toBe(202)
  const run: SelectionRunPublic = await (await finished).json()
  expect(run).toMatchObject({
    id: (await response.json()).run_id,
    trigger: "manual",
    provider: "mock",
    category: "杯具",
    fetch_limit: 2,
    fetched_count: 2,
    inserted_count: 1,
    duplicate_count: 1,
    invalid_count: 0,
  })
  await operator.getByRole("tab", { name: "执行日志" }).click()
  await expect(row).toContainText("成功")
  const cells = row.getByRole("cell")
  for (const i of [2, 3]) await expect(cells.nth(i)).toContainText(/\d+:\d+/)
  await expect(cells.filter({ hasText: /^\d+$/ })).toHaveText([
    "2",
    "1",
    "1",
    "0",
  ])

  await operator.getByRole("tab", { name: "候选商品" }).click()
  const candidate = operator.getByRole("row").filter({ hasText: product })
  await expect(candidate).toContainText("已去重")
  const imported = operator.waitForResponse((r) => r.url().endsWith("/import"))
  await button(candidate, "导入商品库").click()
  await expect(operator.getByText("已导入商品库，进入待审核队列")).toBeVisible()
  await expect(button(candidate, "导入商品库")).toHaveCount(0)
  await button(candidate, "查看商品").click()
  const detail = operator.getByRole("dialog")
  await expect(detail).toContainText(product)
  await expect(detail).toContainText("待审核")

  const importedProduct = await (await imported).json()
  expect(importedProduct.status).toBe("pending_review")
  await approveProduct(page, importedProduct.id)
  const productRow = await openProduct(operator, product)
  await expect(productRow).toContainText("已通过")
  await button(productRow, "上架").click()
  await button(productRow, "下架").click()
  await button(productRow, "编辑").click()
  await detail.getByLabel("售价").fill("35.90")
  await button(detail, "保存").click()
  await expect(productRow).toContainText("待审核")
  await expect(button(productRow, "审核通过")).toHaveCount(0)
})

test("Candidate filters reset server pagination and report import conflicts", async ({
  page,
}) => {
  const runId = crypto.randomUUID()
  const candidates: CandidatePublic[] = Array.from({ length: 21 }, (_, i) => ({
    id: crypto.randomUUID(),
    first_run_id: runId,
    name: `候选杯 ${i + 1}`,
    category: "杯具",
    source_platform: "jd",
    external_id: null,
    image_url: null,
    cost_price: "10.00",
    sale_price: "22.90",
    created_at: "2026-12-20T08:05:02Z",
    imported: false,
    imported_at: null,
    imported_by: null,
    product_id: null,
  }))
  await page.route(
    (url) => url.pathname.endsWith("/selection/candidates/"),
    (route) => {
      const params = new URL(route.request().url()).searchParams
      const skip = Number(params.get("skip"))
      const limit = Number(params.get("limit"))
      const matches = candidates.filter((c) =>
        c.name.includes(params.get("q") ?? ""),
      )
      return route.fulfill({
        json: {
          data: matches.slice(skip, skip + limit),
          count: matches.length,
        },
      })
    },
  )
  const detail = "商品库已有同名同类目商品"
  await page.route("**/selection/candidates/*/import", (route) =>
    route.fulfill({ status: 409, json: { detail } }),
  )
  await page.goto("/selection")
  await page.getByRole("tab", { name: "候选商品" }).click()
  const rows = page.getByRole("row").filter({ hasText: "候选杯" })
  await expect(rows).toHaveCount(20)
  await button(page, "下一页").click()
  await expect(rows).toHaveCount(1)
  await expect(rows).toContainText("候选杯 21")
  await expect(button(page, "下一页")).toBeDisabled()
  await page.getByLabel("商品名称", { exact: true }).fill(" 候选杯 15 ")
  await page.getByLabel("类目", { exact: true }).fill(" 杯具 ")
  await page.getByRole("combobox", { name: "来源平台" }).click()
  await page.getByRole("option", { name: "京东" }).click()
  await page.getByRole("combobox", { name: "导入状态" }).click()
  await page.getByRole("option", { name: "未导入" }).click()
  const search = page.waitForRequest((r) => r.url().includes("imported=false"))
  await button(page, "搜索").click()
  expect(
    Object.fromEntries(new URL((await search).url()).searchParams),
  ).toEqual({
    q: "候选杯 15",
    category: "杯具",
    source_platform: "jd",
    imported: "false",
    skip: "0",
    limit: "20",
  })
  await expect(rows).toContainText("候选杯 15")
  await button(rows, "导入商品库").click()
  await expect(page.getByText(detail)).toBeVisible()
  await expect(button(rows, "查看商品")).toHaveCount(0)
  await button(page, "重置").click()
  await expect(rows).toHaveCount(20)
})
