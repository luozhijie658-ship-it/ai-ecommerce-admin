import { expect, type Page } from "@playwright/test"
import {
  InventoryService,
  type OrderDetail,
  OrdersService,
  ProductsService,
} from "../src/client"
import { approveProduct, button, test } from "./utils/automation"

test.skip(
  process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
  "Order history requires a disposable database",
)

type Api = { baseURL: string | undefined; auth: string }
const fields = {
  category: "杯具",
  source_platform: "1688",
  cost_price: "12.50",
  sale_price: "29.90",
}

async function listed(page: Page, api: Api, name: string) {
  const { data } = await ProductsService.createProduct({
    ...api,
    body: { ...fields, name },
  })
  await approveProduct(page, data.id)
  await ProductsService.updateProductStatus({
    ...api,
    path: { id: data.id },
    body: { status: "listed" },
  })
  await InventoryService.inbound({
    ...api,
    path: { product_id: data.id },
    headers: { "Idempotency-Key": crypto.randomUUID() },
    body: { quantity: 3 },
  })
  return data.id
}

async function stock(api: Api, product_id: string) {
  return (await InventoryService.readStock({ ...api, path: { product_id } }))
    .data.available_stock
}

async function selectProducts(page: Page, keyword: string, names: string[]) {
  await page.goto("/orders")
  await button(page, "创建订单").click()
  const dialog = page.getByRole("dialog")
  await dialog.getByLabel("搜索商品名称").fill(keyword)
  const search = page.waitForResponse((r) => {
    const url = new URL(r.url())
    return (
      r.request().method() === "GET" &&
      url.pathname.endsWith("/products/") &&
      url.searchParams.get("q") === keyword &&
      url.searchParams.get("status") === "listed"
    )
  })
  await button(dialog, "搜索").click()
  expect((await search).ok()).toBe(true)
  for (const name of names)
    await dialog
      .getByRole("checkbox", { name: `选择${name}`, exact: true })
      .check()
  return dialog
}

async function submit(page: Page) {
  const posted = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/orders"),
  )
  await button(page.getByRole("dialog"), "提交订单").click()
  const response = await posted
  expect(response.status()).toBe(201)
  expect(response.request().headers()["idempotency-key"]).toBeTruthy()
  const order: OrderDetail = await response.json()
  await expect(page.getByRole("dialog")).toContainText(order.order_no)
  return order
}

test("Operator sees only listed products, handles insufficient stock and completes an order with admin", async ({
  page,
  api,
  operator,
}) => {
  test.setTimeout(60_000)
  const suffix = crypto.randomUUID().slice(0, 8)
  const name = `下单-${suffix}`
  const id = await listed(page, api, name)
  await ProductsService.createProduct({
    ...api,
    body: { ...fields, name: `待审核-${suffix}` },
  })
  const dialog = await selectProducts(operator, suffix, [name])
  await expect(dialog).not.toContainText(`待审核-${suffix}`)
  const quantity = dialog.getByLabel(`${name}数量`)
  await quantity.fill("4")
  await button(dialog, "提交订单").click()
  await expect(dialog.getByRole("alert")).toContainText("库存不足")
  expect(await stock(api, id)).toBe(3)
  await quantity.fill("2")
  const order = await submit(operator)
  await expect(dialog).toContainText("¥59.80")
  await expect(dialog).toContainText("下单扣减 3 → 1")
  expect(await stock(api, id)).toBe(1)
  const paid = operator.waitForResponse(
    (r) =>
      r.request().method() === "PATCH" &&
      r.url().endsWith(`/orders/${order.id}/status`),
  )
  await button(dialog, "确认付款").click()
  expect((await paid).request().postDataJSON()).toEqual({
    status: "paid",
    expected_status: "pending",
    expected_version: 1,
  })
  await expect(dialog).toContainText("已付款")

  await page.getByRole("link", { name: "订单管理", exact: true }).click()
  await page.getByRole("combobox", { name: "订单状态" }).click()
  await page.getByRole("option", { name: "已付款" }).click()
  const row = page.getByRole("row").filter({ hasText: order.order_no })
  await button(row, "订单详情").click()
  const detail = page.getByRole("dialog")
  await button(detail, "确认发货").click()
  await expect(detail).toContainText("已发货")
  await expect(button(detail, "取消订单")).toHaveCount(0)
  await button(detail, "确认完成").click()
  await expect(detail).toContainText("已完成")
  await expect(button(detail, "取消订单")).toHaveCount(0)
  expect(await stock(api, id)).toBe(1)
})

test("Pending and paid cancellations return every item and keep the deletion guard after delisting", async ({
  page,
  api,
  operator,
}) => {
  test.setTimeout(60_000)
  const suffix = crypto.randomUUID().slice(0, 8)
  const names = [`退回甲-${suffix}`, `退回乙-${suffix}`]
  const ids = [
    await listed(page, api, names[0]),
    await listed(page, api, names[1]),
  ]
  for (const actor of [page, operator]) {
    const dialog = await selectProducts(actor, suffix, names)
    await dialog.getByLabel(`${names[0]}数量`).fill("2")
    if (actor === operator) {
      await dialog.getByRole("combobox", { name: "订单来源" }).click()
      await actor.getByRole("option", { name: "外部同步（模拟）" }).click()
      await dialog.getByLabel("外部订单号").fill(`mock-${suffix}`)
    }
    const order = await submit(actor)
    expect(order.source).toBe(actor === page ? "manual" : "external_sync")
    expect(await Promise.all(ids.map((id) => stock(api, id)))).toEqual([1, 2])
    if (actor === operator) {
      await button(dialog, "确认付款").click()
      await expect(dialog).toContainText("已付款")
    }
    await button(dialog, "取消订单").click()
    await expect(dialog).toContainText("退回可售库存")
    await button(dialog, "确认取消").click()
    await expect(dialog).toContainText("库存已退回，回滚流水与订单数量一致")
    await expect(dialog).toContainText("取消退回 1 → 3")
    await expect(dialog).toContainText("取消退回 2 → 3")
    await expect(button(dialog, "取消订单")).toHaveCount(0)
    expect(await Promise.all(ids.map((id) => stock(api, id)))).toEqual([3, 3])
    const { data } = await OrdersService.readOrder({
      ...api,
      path: { order_id: order.id },
    })
    expect(data.status).toBe("canceled")
    expect(
      data.inventory_logs.filter((l) => l.kind === "order_canceled"),
    ).toHaveLength(2)
    await actor.keyboard.press("Escape")
  }
  await page.goto("/products")
  await page.getByLabel("商品名称", { exact: true }).fill(names[0])
  await button(page, "搜索").click()
  const row = page.getByRole("row").filter({ hasText: names[0] })
  await button(row, "下架").click()
  await button(row, "删除").click()
  const deletion = page.waitForResponse(
    (r) =>
      r.request().method() === "DELETE" &&
      r.url().endsWith(`/products/${ids[0]}`),
  )
  await button(page.getByRole("dialog"), "确认删除").click()
  expect((await deletion).status()).toBe(409)
  await expect(page.getByRole("dialog")).toBeHidden()
  await expect(page.getByText(/商品存在订单历史，不能删除/)).toBeVisible()
  await expect(row).toBeVisible()
})

test("Retry after a lost order receipt uses the same key and deducts inventory only once", async ({
  page,
  api,
}) => {
  const name = `重发订单-${crypto.randomUUID().slice(0, 8)}`
  const id = await listed(page, api, name)
  const dialog = await selectProducts(page, name, [name])
  const keys: string[] = []
  await page.route("**/api/v1/orders", async (route) => {
    const request = route.request()
    if (request.method() !== "POST") return route.continue()
    expect(request.postDataJSON()).toEqual({
      source: "manual",
      items: [{ product_id: id, quantity: 1 }],
    })
    keys.push(request.headers()["idempotency-key"])
    if (keys.length === 1) {
      expect((await route.fetch()).status()).toBe(201)
      return route.abort()
    }
    return route.continue()
  })
  await button(dialog, "提交订单").click()
  await expect(dialog.getByRole("alert")).toContainText("无法连接")
  await submit(page)
  expect(keys).toHaveLength(2)
  expect(keys[0]).toEqual(keys[1])
  expect(await stock(api, id)).toBe(2)
})
