import { expect, type Page } from "@playwright/test"
import {
  type ListingBatch,
  type ListingTaskPublic,
  type ProductPublic,
  ProductsService,
} from "../src/client"
import { approveProduct, button, test } from "./utils/automation"

const fields = {
  category: "杯具",
  source_platform: "1688",
  cost_price: "12.50",
  sale_price: "29.90",
}
const row = (page: Page, name: string) =>
  page.getByRole("row").filter({ hasText: name })

async function selectPlatform(page: Page, count: number, name: string) {
  await button(page, `自动上架（${count}）`).click()
  const dialog = page.getByRole("dialog")
  const confirm = button(dialog, "确认上架")
  await expect(confirm).toBeDisabled()
  await dialog.getByRole("combobox", { name: "目标平台" }).click()
  await page.getByRole("option", { name }).click()
  return confirm
}

test("Operators batch reviewed products and retry only the failed task, preserving both attempts", async ({
  api,
  operator,
  page,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1" ||
      process.env.PLAYWRIGHT_LISTING_FAILURE !== "1",
    "Requires a disposable database and a mock worker rejecting E2E首次失败- once.",
  )
  test.setTimeout(60_000)
  const suffix = crypto.randomUUID().slice(0, 8)
  const names = [`E2E上架-${suffix}`, `E2E首次失败-${suffix}`]
  const ids: string[] = []
  for (const name of names) {
    const { data } = await ProductsService.createProduct({
      ...api,
      body: { ...fields, name },
    })
    ids.push(data.id)
    await approveProduct(page, data.id)
  }
  await operator.goto("/")
  await operator.getByRole("link", { name: "自动上架" }).click()
  await operator.getByRole("tab", { name: "发起上架" }).click()
  await operator.getByLabel("商品名称", { exact: true }).fill(suffix)
  await button(operator, "搜索").click()
  for (const name of names)
    await row(operator, name).getByRole("checkbox").check()
  const confirm = await selectPlatform(operator, 2, "京东")
  const posted = operator.waitForResponse(
    (r) =>
      r.request().method() === "POST" && r.url().endsWith("/listing/tasks/"),
  )
  await confirm.click()
  const response = await posted
  expect(response.status()).toBe(202)
  const batch: ListingBatch = await response.json()
  expect(response.request().headers()["idempotency-key"]).toBe(batch.batch_id)
  expect(response.request().postDataJSON()).toEqual({
    platform: "jd",
    product_ids: expect.arrayContaining(ids),
  })
  expect(batch.tasks.map((task) => task.status)).toEqual(["queued", "queued"])
  await expect(operator.getByLabel("批次 ID")).toHaveValue(batch.batch_id)
  const success = row(operator, names[0])
  const failed = row(operator, names[1])
  await expect(success).toContainText(`mock-jd-${ids[0]}`, { timeout: 15_000 })
  await expect(success).toContainText("模拟")
  await expect(button(success, "重试")).toHaveCount(0)
  await expect(failed).toContainText("PLATFORM_REJECTED", { timeout: 15_000 })
  await expect(failed).toContainText("平台暂时拒绝发布")
  expect(
    (await ProductsService.readProduct({ ...api, path: { id: ids[1] } })).data
      .status,
  ).toBe("approved")
  const task = batch.tasks.find((item) => item.product_id === ids[1])!
  const retried = operator.waitForResponse(
    (r) =>
      r.url().endsWith(`/listing/tasks/${task.task_id}/retry`) &&
      r.request().method() === "POST",
  )
  await button(failed, "重试").click()
  const retry = await retried
  expect(retry.status()).toBe(202)
  expect(retry.request().postDataJSON()).toEqual({ failed_attempt_no: 1 })
  expect(retry.request().headers()["idempotency-key"]).toBeUndefined()
  expect(await retry.json()).toMatchObject({
    task_id: task.task_id,
    attempt_no: 2,
  })
  await expect(failed).toContainText(`mock-jd-${ids[1]}`, { timeout: 15_000 })
  await expect(
    failed.getByRole("link", { name: "模拟商品链接" }),
  ).toHaveAttribute("href", `https://mock.example.invalid/jd/${ids[1]}`)
  await button(failed, "执行日志").click()
  const dialog = operator.getByRole("dialog")
  await expect(dialog).toContainText(task.task_id)
  const attempts = dialog.getByRole("listitem")
  await expect(attempts).toHaveCount(2)
  await expect(attempts.first()).toContainText("成功")
  await expect(attempts.last()).toContainText("PLATFORM_REJECTED")
  await operator.keyboard.press("Escape")
  for (const id of ids) {
    const { data } = await ProductsService.readProduct({ ...api, path: { id } })
    expect(data.status).toBe("listed")
  }
})

test("Product library replays a lost single-item receipt with the same request key", async ({
  api,
  page,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Requires a disposable database and mock worker",
  )
  const name = `单件上架-${crypto.randomUUID().slice(0, 8)}`
  const { data } = await ProductsService.createProduct({
    ...api,
    body: { ...fields, name },
  })
  await approveProduct(page, data.id)
  await page.goto("/products")
  await page.getByLabel("商品名称", { exact: true }).fill(name)
  await button(page, "搜索").click()
  await row(page, name).getByRole("checkbox").check()
  const keys: string[] = []
  await page.route("**/listing/tasks/", async (route) => {
    if (route.request().method() !== "POST") return route.continue()
    keys.push(route.request().headers()["idempotency-key"])
    if (keys.length === 1) {
      // Let the real API commit, then simulate losing its response.
      expect((await route.fetch()).status()).toBe(202)
      return route.abort()
    }
    return route.continue()
  })
  const confirm = await selectPlatform(page, 1, "淘宝")
  await confirm.click()
  await button(page.getByRole("dialog"), "重新发送").click()
  await expect(row(page, name)).toContainText(`mock-taobao-${data.id}`, {
    timeout: 15_000,
  })
  expect(keys).toHaveLength(2)
  expect(keys[1]).toBe(keys[0])
  await expect(page.getByLabel("批次 ID")).toHaveValue(keys[0])
  await page.getByLabel("商品 ID").fill(data.id)
  await button(page, "搜索").click()
  await page.getByRole("combobox", { name: "任务状态" }).click()
  await page.getByRole("option", { name: "成功" }).click()
  await expect(row(page, name)).toContainText("第 1 次")
  await expect(
    page.getByRole("navigation", { name: "上架任务分页" }),
  ).toContainText("共 1 条")
})

function listingFixture() {
  const id = crypto.randomUUID()
  const created = new Date().toISOString()
  const product: ProductPublic = {
    ...fields,
    id,
    name: "未决商品",
    version: 2,
    status: "approved",
    created_at: created,
    updated_at: created,
  }
  const task: ListingTaskPublic = {
    id: crypto.randomUUID(),
    batch_id: crypto.randomUUID(),
    product_id: id,
    product_ref: id,
    approved_version: 2,
    platform: "taobao",
    provider: "mock",
    created_at: created,
    requested_by: null,
    attempt_no: 3,
    status: "failed",
    queued_at: created,
    started_at: created,
    finished_at: created,
    error_code: "RESULT_UNKNOWN",
    error_message: "平台结果待核实",
    outcome_unknown: true,
    external_product_id: null,
    external_url: null,
  }
  return { product, task }
}

test("Task list and open logs follow queued and running attempts and stop polling at success", async ({
  page,
}) => {
  const { product, task } = listingFixture()
  Object.assign(task, {
    attempt_no: 1,
    status: "queued",
    started_at: null,
    finished_at: null,
    error_code: null,
    error_message: null,
    outcome_unknown: false,
  })
  let listReads = 0
  let detailReads = 0
  await page.clock.install()
  await page.route(`**/products/${product.id}`, (route) =>
    route.fulfill({ json: product }),
  )
  await page.route(
    (url) => url.pathname.endsWith("/listing/tasks/"),
    (route) => {
      listReads++
      return route.fulfill({ json: { data: [task], count: 1 } })
    },
  )
  await page.route(`**/listing/tasks/${task.id}`, (route) => {
    detailReads++
    return route.fulfill({ json: task })
  })
  await page.route(
    (url) => url.pathname.endsWith(`/${task.id}/attempts`),
    (route) => route.fulfill({ json: { data: [task], count: 1 } }),
  )
  await page.goto("/listing")
  const item = row(page, product.name)
  await expect(item).toContainText("排队中")
  await button(item, "执行日志").click()
  const log = page.getByRole("dialog").getByRole("listitem")
  await expect(log).toContainText("排队中")
  task.status = "running"
  task.started_at = new Date().toISOString()
  await page.clock.fastForward(2000)
  await expect(log).toContainText("执行中")
  task.status = "succeeded"
  task.finished_at = new Date().toISOString()
  task.external_product_id = "mock-taobao-poll"
  product.status = "listed"
  product.version++
  await page.clock.fastForward(2000)
  await expect(log).toContainText("成功")
  await expect(page.getByRole("table", { includeHidden: true })).toContainText(
    task.external_product_id,
  )
  await page.clock.runFor(500)
  const reads = [listReads, detailReads]
  await page.clock.fastForward(9000)
  await expect(log).toContainText("成功")
  expect([listReads, detailReads]).toEqual(reads)
})

test("Unknown platform outcomes block new writes and retry conflicts refresh the approval", async ({
  page,
}) => {
  const { product, task } = listingFixture()
  await page.route(
    (url) => url.pathname.endsWith("/products/"),
    (route) => route.fulfill({ json: { data: [product], count: 1 } }),
  )
  await page.route(`**/products/${product.id}`, (route) =>
    route.fulfill({ json: product }),
  )
  await page.route(
    (url) => url.pathname.endsWith("/listing/tasks/"),
    (route) => route.fulfill({ json: { data: [task], count: 1 } }),
  )
  await page.route(`**/listing/tasks/${task.id}/retry`, (route) => {
    expect(route.request().postDataJSON()).toEqual({ failed_attempt_no: 3 })
    product.status = "listed"
    product.version++
    return route.fulfill({
      status: 409,
      json: { detail: "任务已重试或商品审批版本已变化，请刷新" },
    })
  })
  await page.goto("/products")
  const item = row(page, product.name)
  await expect(item).toContainText("上架结果待确认")
  await expect(item.getByRole("checkbox")).toBeDisabled()
  for (const label of ["上架", "编辑", "删除"])
    await expect(button(item, label)).toBeDisabled()
  await item.getByRole("link", { name: /查看任务/ }).click()
  await expect(item).toContainText("重试将先核对平台结果")
  await button(item, "重试").click()
  await expect(
    page.getByText("任务已重试或商品审批版本已变化，请刷新"),
  ).toBeVisible()
  await expect(button(item, "重试")).toBeDisabled()
})
