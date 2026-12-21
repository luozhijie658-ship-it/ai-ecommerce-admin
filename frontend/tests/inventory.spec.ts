import { expect, type Page } from "@playwright/test"
import {
  InventoryService,
  ProductsService,
  type StockChange,
} from "../src/client"
import { button, test } from "./utils/automation"

const row = (page: Page, text: string) =>
  page.getByRole("row").filter({ hasText: text })

test("Admin sets the threshold, operator confirms an alert and checks stock movements at the boundary", async ({
  api,
  operator,
  page,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Requires a disposable inventory ledger",
  )
  test.setTimeout(60_000)
  const name = `库存回归-${crypto.randomUUID().slice(0, 8)}`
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
  await page.goto("/")
  await page.getByRole("link", { name: "库存管理", exact: true }).click()
  await page.getByLabel("商品 ID").fill(product.id)
  await button(page, "搜索").click()
  const adminRow = row(page, name)
  await button(adminRow, "设置阈值").click()
  const threshold = page.getByRole("dialog")
  await threshold.getByLabel("低库存阈值").fill("5")
  await button(threshold, "保存阈值").click()
  await expect(adminRow).toContainText("待确认")
  await operator.goto(`/inventory?productId=${product.id}`)
  const stock = row(operator, name)
  await expect(stock).toContainText("低库存")
  await expect(button(stock, "设置阈值")).toHaveCount(0)
  await stock.getByRole("link", { name: /低库存/ }).click()
  await button(operator, "确认告警").click()
  await expect(row(operator, product.id)).toContainText("已确认")
  await operator.getByRole("tab", { name: "商品库存" }).click()
  await button(operator, "仅看低库存").click()
  await expect(stock).toContainText("已确认")

  await button(stock, "入库").click()
  const dialog = operator.getByRole("dialog")
  await dialog.getByLabel("入库数量").fill("5")
  await dialog.getByLabel("备注").fill("到货五件")
  const posted = operator.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith(`/stocks/${product.id}/inbound`),
  )
  await button(dialog, "确认入库").click()
  const inbound = await posted
  expect(inbound.request().headers()["idempotency-key"]).toBeTruthy()
  expect(inbound.request().postDataJSON()).toEqual({
    quantity: 5,
    note: "到货五件",
  })
  expect(await inbound.json()).toMatchObject({
    available_stock: 5,
    low_stock: false,
    alert: null,
  })
  await expect(operator.getByText("暂无符合条件的商品")).toBeVisible()
  await button(operator, "仅看低库存").click()
  await expect(stock).toContainText("正常")
  await operator.getByRole("tab", { name: "低库存告警" }).click()
  await expect(row(operator, product.id)).toContainText("已解决")
  await operator.getByRole("tab", { name: "商品库存" }).click()

  await button(stock, "盘点").click()
  await dialog.getByLabel("实盘数量").fill("3")
  await dialog.getByLabel("备注").fill("盘亏两件")
  const counted = operator.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith(`/stocks/${product.id}/count`),
  )
  await button(dialog, "确认盘点").click()
  const count = await counted
  expect(count.request().headers()["idempotency-key"]).toBeTruthy()
  expect(count.request().postDataJSON()).toEqual({
    counted_stock: 3,
    note: "盘亏两件",
  })
  await expect(stock).toContainText("待确认")
  await stock.getByRole("link", { name: "库存流水" }).click()
  await expect(row(operator, "盘亏两件")).toContainText("5 → 3 (-2)")
  await expect(row(operator, "到货五件")).toContainText("0 → 5 (+5)")
  await operator.getByRole("combobox", { name: "流水类型" }).click()
  await operator.getByRole("option", { name: "盘点调整" }).click()
  await expect(row(operator, "到货五件")).toHaveCount(0)
  await expect(row(operator, "盘亏两件")).toContainText("盘点调整")
})

test("Replaying a lost inbound receipt keeps one ledger entry, unchanged counts add none", async ({
  api,
  page,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Requires a disposable inventory ledger",
  )
  const name = `幂等入库-${crypto.randomUUID().slice(0, 8)}`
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
  const keys: string[] = []
  await page.route(`**/stocks/${product.id}/inbound`, async (route) => {
    if (route.request().method() !== "POST") return route.continue()
    keys.push(route.request().headers()["idempotency-key"])
    if (keys.length === 1) {
      expect((await route.fetch()).status()).toBe(200)
      return route.abort()
    }
    return route.continue()
  })
  await page.goto(`/inventory?productId=${product.id}`)
  const stock = row(page, name)
  const dialog = page.getByRole("dialog")
  await button(stock, "入库").click()
  await dialog.getByLabel("入库数量").fill("7")
  await button(dialog, "确认入库").click()
  await expect(
    page.getByText("无法连接服务器，请检查网络后重试。"),
  ).toBeVisible()
  await button(dialog, "确认入库").click()
  await expect(dialog).toBeHidden()
  expect(keys).toHaveLength(2)
  expect(keys[0]).toBeTruthy()
  expect(keys[1]).toBe(keys[0])
  await button(stock, "盘点").click()
  await dialog.getByLabel("实盘数量").fill("7")
  const counted = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith(`/stocks/${product.id}/count`),
  )
  await button(dialog, "确认盘点").click()
  const result: StockChange = await (await counted).json()
  expect(result.available_stock).toBe(7)
  expect(result.inventory_log).toBeNull()
  const { data } = await InventoryService.readLogs({
    ...api,
    query: { product_id: product.id },
  })
  expect(data.count).toBe(1)
  expect(data.data[0]).toMatchObject({
    kind: "inbound",
    delta: 7,
    quantity_before: 0,
    quantity_after: 7,
  })
})
