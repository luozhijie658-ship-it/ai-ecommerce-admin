import { expect, type Locator, type Page } from "@playwright/test"
import {
  ComparisonService,
  type ComparisonSummary,
  type ProductPublic,
  ProductsService,
} from "../src/client"
import { button, test } from "./utils/automation"

const tab = (scope: Page | Locator, name: string) =>
  scope.getByRole("tab", { name, exact: true })
const rowFor = (page: Page, name: string) =>
  page.getByRole("row").filter({ has: button(page, name) })

const productFields = {
  category: "杯具",
  source_platform: "1688",
  cost_price: "12.50",
  sale_price: "29.90",
}

async function openDetail(page: Page, name: string) {
  await page.goto("/products")
  await page.getByLabel("商品名称", { exact: true }).fill(name)
  await button(page, "搜索").click()
  await button(rowFor(page, name), name).click()
  const detail = page.getByRole("dialog")
  await tab(detail, "自动比价").click()
  return detail
}

async function refresh(page: Page, detail: Locator) {
  const queued = page.waitForResponse(
    (response) =>
      response.url().endsWith("/comparison/refresh") &&
      response.request().method() === "POST",
  )
  const progress = page.waitForResponse(
    (response) =>
      response.request().method() === "GET" &&
      response.url().includes("/comparison/runs/"),
  )
  await button(detail, "刷新比价").click()
  const response = await queued
  expect(response.status()).toBe(202)
  expect(response.request().postData()).toBeNull()
  expect((await progress).url()).toContain((await response.json()).run_id)
  await expect(button(detail, "刷新比价")).toBeEnabled({ timeout: 12_000 })
}

test("Both roles refresh from product details and see snapshots, alerts and history", async ({
  page,
  operator,
  api,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Run with the offline comparison worker on a disposable database",
  )
  test.setTimeout(60_000)
  const name = `多平台比价 ${crypto.randomUUID().slice(0, 8)}`
  const { data: product } = await ProductsService.createProduct({
    ...api,
    body: { name, ...productFields },
  })
  try {
    const dialog = await openDetail(page, name)
    await expect(dialog).toContainText("暂无报价")
    await expect(dialog).not.toContainText("¥0.00")
    await tab(dialog, "比价目标").click()
    const sku = dialog.getByLabel("竞品 SKU")
    await sku.fill(" tb-cup-1 ")
    await button(dialog, "添加目标").click()
    const target = dialog.getByRole("row").filter({ hasText: "tb-cup-1" })
    await button(target, "停用").click()
    await expect(target).toContainText("已停用")
    await button(target, "启用").click()
    await expect(target).toContainText("已启用")
    await dialog.getByRole("combobox", { name: "竞品平台" }).click()
    await page.getByRole("option", { name: "京东" }).click()
    await sku.fill("jd-cup-2")
    await button(dialog, "添加目标").click()
    await expect(
      dialog.getByRole("row").filter({ hasText: "jd-cup-2" }),
    ).toContainText("已启用")

    const view = await openDetail(operator, name)
    await tab(view, "比价目标").click()
    await expect(view).toContainText("tb-cup-1")
    await expect(
      view.getByRole("button", { name: /添加目标|启用|停用/ }),
    ).toHaveCount(0)
    await tab(view, "价格快照").click()
    await refresh(operator, view)
    for (const value of [
      "¥29.90",
      "¥24.90",
      "¥32.00",
      "+¥5.00",
      "+20.08%",
      "低价预警 ≥10%",
    ]) {
      await expect(view).toContainText(value)
    }
    await expect(view).not.toContainText("异常波动 ≥50%")
    const snapshots = view.getByRole("table", { name: "多平台价格快照" })
    await expect(snapshots).toContainText("淘宝")
    await expect(snapshots).toContainText("京东")
    await tab(view, "价格历史").click()
    await expect(
      view.getByRole("table", { name: "价格历史记录" }).getByRole("row"),
    ).toHaveCount(3)
    await expect(view.getByRole("figure", { name: "价格趋势" })).toBeVisible()

    await tab(dialog, "价格快照").click()
    await refresh(page, dialog)
    await expect(dialog).toContainText("异常波动 ≥50%")
    await expect(dialog).not.toContainText("低价预警 ≥10%")
    await expect(dialog).toContainText("-¥2.10")
    await expect(dialog).toContainText("-6.56%")
    await expect(
      dialog.getByRole("row").filter({ hasText: "tb-cup-1" }),
    ).toContainText("¥12.45")
    await tab(dialog, "价格历史").click()
    const history = dialog.getByRole("table", { name: "价格历史记录" })
    await expect(history.getByRole("row")).toHaveCount(5)
    await dialog.getByRole("combobox", { name: "历史平台" }).click()
    await page.getByRole("option", { name: "淘宝" }).click()
    await expect(history.getByRole("row")).toHaveCount(3)
    await expect(history).toContainText("异常")
    await expect(history).not.toContainText("jd-cup-2")
    await expect(dialog.getByRole("figure")).toContainText("共 2 次")
    await button(dialog, "Close").click()
    await expect(dialog).not.toBeVisible()
    await page.getByRole("link", { name: "自动比价" }).click()
    const row = rowFor(page, name)
    for (const text of ["¥29.90", "-¥2.10", "-6.56%", "异常波动 ≥50%"]) {
      await expect(row).toContainText(text)
    }
    await button(row, "刷新").click()
    await expect(row).toContainText("低价预警 ≥10%", { timeout: 12_000 })
    await expect(row).not.toContainText("异常波动 ≥50%")
  } finally {
    await ProductsService.deleteProduct({ ...api, path: { id: product.id } })
  }
})

test("Batch refresh reports target conflicts independently of successful products", async ({
  operator,
  api,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Run with the offline comparison worker on a disposable database",
  )
  const prefix = `批量比价 ${crypto.randomUUID().slice(0, 8)}`
  const products: ProductPublic[] = []
  try {
    for (const suffix of ["淘宝", "京东", "未绑定"]) {
      const { data } = await ProductsService.createProduct({
        ...api,
        body: { name: prefix + suffix, ...productFields },
      })
      products.push(data)
      if (suffix !== "未绑定")
        await ComparisonService.createTarget({
          ...api,
          path: { product_id: data.id },
          body: {
            platform: suffix === "淘宝" ? "taobao" : "jd",
            external_sku: "0000123",
          },
        })
    }
    await operator.goto("/comparison")
    await operator.getByLabel("商品名称", { exact: true }).fill(prefix)
    await button(operator, "搜索").click()
    for (const product of products) {
      const row = rowFor(operator, product.name)
      await expect(row).toContainText("暂无报价")
    }
    await operator.setViewportSize({ width: 390, height: 844 })
    await operator.getByRole("checkbox", { name: "全选本页可刷新商品" }).click()
    const first = rowFor(operator, products[0].name).getByRole("checkbox")
    await first.click()
    await expect(button(operator, "批量刷新（2）")).toBeEnabled()
    await first.click()
    await button(operator, "批量刷新（3）").click()
    await expect(operator.getByRole("alert")).toContainText(
      `${prefix}未绑定 · 该商品没有启用的比价目标`,
    )
    await expect(rowFor(operator, products[0].name)).toContainText("¥24.90", {
      timeout: 12_000,
    })
    await expect(rowFor(operator, products[1].name)).toContainText("¥32.00", {
      timeout: 12_000,
    })
    await expect(rowFor(operator, products[2].name)).not.toContainText("¥0.00")
    await expect(button(operator, "批量刷新")).toBeDisabled()
  } finally {
    await Promise.all(
      products.map(({ id }) =>
        ProductsService.deleteProduct({ ...api, path: { id } }),
      ),
    )
  }
})

test("Failed batches show the worker error and a rounded 10.00% alone does not trigger the alert", async ({
  page,
}) => {
  const now = new Date().toISOString()
  const product: ProductPublic = {
    ...productFields,
    name: "无效报价",
    id: crypto.randomUUID(),
    status: "approved",
    version: 2,
    created_at: now,
    updated_at: now,
  }
  const summary: ComparisonSummary = {
    product_id: product.id,
    provider: "mock",
    sale_price: "29.90",
    run_id: crypto.randomUUID(),
    run_status: "failed",
    refreshed_at: now,
    active_run_id: null,
    quotes: [],
    has_anomaly: false,
    low_price_alert: false,
    min_price: null,
    max_price: null,
    price_diff: null,
    price_diff_pct: null,
  }
  await page.route(
    (url) => url.pathname.endsWith("/products/"),
    (route) => route.fulfill({ json: { data: [product], count: 1 } }),
  )
  const url = `**/products/${product.id}/comparison/`
  await page.route(url, (route) => route.fulfill({ json: summary }))
  await page.route(`${url}runs/*`, (route) =>
    route.fulfill({ json: { status: "failed", error: "采集超时，请重试" } }),
  )
  await page.goto("/comparison")
  const row = rowFor(page, product.name)
  await expect(row).toContainText("采集失败")
  await expect(row).toContainText("采集超时，请重试")
  await expect(row).not.toContainText("¥0.00")
  await expect(row.getByRole("cell").filter({ hasText: "—" })).toHaveCount(4)
  Object.assign(summary, {
    run_status: "succeeded",
    sale_price: "1100.03",
    min_price: "1000.03",
    max_price: "1000.03",
    price_diff: "100.00",
    price_diff_pct: "10.00",
  })
  await page.reload()
  await expect(row).toContainText("+10.00%")
  await expect(row).not.toContainText("低价预警")
})
