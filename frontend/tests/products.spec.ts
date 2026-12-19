import { expect, type Locator, type Page, test } from "@playwright/test"
import { LoginService, ProductsService, UsersService } from "../src/client"
import { firstSuperuser, firstSuperuserPassword } from "./config"
import { createUser } from "./utils/privateApi"
import { randomEmail, randomPassword } from "./utils/random"
import { logInUser } from "./utils/user"

const button = (scope: Page | Locator, name: string) =>
  scope.getByRole("button", { name, exact: true })

const generateImage = "**/api/v1/products/generate-image"

async function adminApiOptions() {
  const baseURL = process.env.VITE_API_URL
  const { data } = await LoginService.loginAccessToken({
    baseURL,
    body: { username: firstSuperuser, password: firstSuperuserPassword },
  })
  return { baseURL, auth: data.access_token }
}

// The pagination fixture changes the contents of the first page.
test.describe.configure({ mode: "default" })

test("Operators and admins share products and follow the review lifecycle", async ({
  page: admin,
  browser,
  baseURL,
}) => {
  test.setTimeout(60_000)
  const options = await adminApiOptions()
  const email = randomEmail()
  const password = randomPassword()
  const user = await createUser({ email, password })
  let operator: Page | undefined
  try {
    const name = `白瓷马克杯 ${user.id.slice(0, 8)}`
    operator = await browser.newPage({
      baseURL,
      storageState: { cookies: [], origins: [] },
    })
    const operatorRow = operator.getByRole("row").filter({ hasText: name })
    const adminRow = admin.getByRole("row").filter({ hasText: name })
    const form = operator.getByRole("dialog")
    const adminDialog = admin.getByRole("dialog")

    await logInUser(operator, email, password)
    await operator.goto("/products")
    const original = new URL("/images/sample-mug.webp", operator.url()).href
    await button(operator, "新增商品").click()
    await form.getByLabel("商品名称").fill(name)
    await form.getByLabel("类目").fill("杯具")
    await form.getByLabel("来源平台").fill("1688")
    await form.getByLabel("成本价").fill("12.50")
    await form.getByLabel("售价").fill("29.90")
    await form.getByLabel("主图 URL").fill(original)
    await expect(button(form, "AI 生成商品图")).toBeEnabled()
    await expect(form.getByAltText("商品主图预览")).toHaveAttribute(
      "src",
      original,
    )

    const created = operator.waitForResponse(
      (r) => r.request().method() === "POST" && r.url().endsWith("/products/"),
    )
    await button(form, "保存").click()
    const response = await created
    expect(response.ok()).toBe(true)
    expect(response.request().postDataJSON()).toEqual({
      name,
      category: "杯具",
      source_platform: "1688",
      cost_price: "12.50",
      sale_price: "29.90",
      image_url: original,
    })
    await expect(operatorRow).toContainText("待审核")
    await expect(button(operatorRow, "审核通过")).toHaveCount(0)
    await expect(button(operatorRow, "上架")).toHaveCount(0)
    await expect(button(operatorRow, "删除")).toHaveCount(0)

    await admin.goto("/products")
    await expect(adminRow).toContainText("待审核")
    await button(adminRow, name).click()
    for (const value of [name, "杯具", "1688", "12.50", "29.90"]) {
      await expect(adminDialog).toContainText(value)
    }
    await admin.keyboard.press("Escape")
    await button(adminRow, "审核通过").click()
    await expect(adminRow).toContainText("已审核")

    // Changing an approved product requires a new review.
    await button(adminRow, "编辑").click()
    await expect(adminDialog).toContainText("重新审核")
    const image = `${original}?generated=1`
    const description = "浅色背景，柔和侧光"
    await admin.route(generateImage, async (route) => {
      expect(route.request().method()).toBe("POST")
      expect(route.request().postDataJSON()).toEqual({
        name,
        category: "杯具",
        description,
      })
      await expect(button(adminDialog, "生成中…")).toBeDisabled()
      await expect(button(adminDialog, "保存")).toBeDisabled()
      await route.fulfill({ json: { image_url: image } })
    })
    await adminDialog.getByLabel("补充描述").fill(description)
    await button(adminDialog, "AI 生成商品图").click()
    await expect(adminDialog.getByLabel("主图 URL")).toHaveValue(image)
    await expect(adminDialog.getByAltText("商品主图预览")).toHaveAttribute(
      "src",
      image,
    )
    await expect(button(adminDialog, "保存")).toBeEnabled()
    await adminDialog.getByLabel("售价").fill("32.90")
    await button(adminDialog, "保存").click()
    await expect(adminRow).toContainText("待审核")
    await expect(button(adminRow, "上架")).toHaveCount(0)
    await button(adminRow, "审核通过").click()
    await expect(adminRow).toContainText("已审核")

    await operator.reload()
    await expect(operatorRow).toContainText("32.90")
    await button(operatorRow, "上架").click()
    await expect(operatorRow).toContainText("已上架")
    await expect(button(operatorRow, "编辑")).toHaveCount(0)
    await admin.reload()
    await expect(adminRow).toContainText("已上架")
    await expect(button(adminRow, "编辑")).toHaveCount(0)
    await expect(button(adminRow, "删除")).toHaveCount(0)

    await button(operatorRow, "下架").click()
    await expect(operatorRow).toContainText("已下架")
    await button(operatorRow, "重新上架").click()
    await expect(operatorRow).toContainText("已上架")
    await button(operatorRow, "下架").click()
    await expect(operatorRow).toContainText("已下架")
    await expect(button(operatorRow, "删除")).toHaveCount(0)

    // Clearing the image is a real edit even when all other fields stay the same.
    await button(operatorRow, "编辑").click()
    await expect(form.getByLabel("主图 URL")).toHaveValue(image)
    await button(form, "清空").click()
    await expect(form.getByLabel("主图 URL")).toHaveValue("")
    const updated = operator.waitForResponse(
      (r) => r.request().method() === "PUT" && r.url().includes("/products/"),
    )
    await button(form, "保存").click()
    expect((await updated).request().postDataJSON()).toEqual({
      image_url: null,
    })
    await expect(operatorRow).toContainText("待审核")
    await expect(button(operatorRow, "重新上架")).toHaveCount(0)

    await admin.reload()
    await expect(adminRow).toContainText("待审核")
    await expect(adminRow.locator("img")).toHaveAttribute(
      "src",
      "/images/product-placeholder.webp",
    )
    await button(adminRow, "删除").click()
    await button(admin, "确认删除").click()
    await expect(adminRow).toHaveCount(0)
    const refreshed = operator.waitForResponse(
      (r) => r.request().method() === "GET" && r.url().includes("/products/"),
    )
    await operator.reload()
    expect((await refreshed).ok()).toBe(true)
    await expect(operatorRow).toHaveCount(0)
  } finally {
    try {
      await operator?.close()
    } finally {
      await UsersService.deleteUser({ ...options, path: { user_id: user.id } })
    }
  }
})

test("Generation validates the product and keeps the original image on failure", async ({
  page,
}) => {
  const detail = "生图服务暂时不可用，请稍后重试。"
  let requests = 0
  await page.route(generateImage, (route) => {
    requests++
    return route.fulfill({ status: 502, json: { detail } })
  })
  await page.goto("/products")
  await button(page, "新增商品").click()
  const form = page.getByRole("dialog")
  const generate = button(form, "AI 生成商品图")
  await generate.click()
  await expect(form.getByText("请输入商品名称")).toBeVisible()
  await expect(form.getByText("请输入类目")).toBeVisible()
  expect(requests).toBe(0)

  const original = new URL("/images/sample-lamp.webp", page.url()).href
  await form.getByLabel("商品名称").fill("台灯")
  await form.getByLabel("类目").fill("灯具")
  await form.getByLabel("主图 URL").fill(original)
  await generate.click()
  await expect(form.getByRole("alert")).toContainText(detail)
  expect(requests).toBe(1)
  await expect(generate).toBeEnabled()
  await expect(form.getByLabel("主图 URL")).toHaveValue(original)
  await expect(form.getByAltText("商品主图预览")).toHaveAttribute(
    "src",
    original,
  )
})

test("Reject invalid prices and image URLs before submission", async ({
  page,
}) => {
  await page.goto("/products")
  await button(page, "新增商品").click()
  const form = page.getByRole("dialog")
  await form.getByLabel("成本价").fill("-1")
  await form.getByLabel("售价").fill("1.000")
  await form.getByLabel("主图 URL").fill("file:///photo.jpg")
  await button(form, "保存").click()
  await expect(form.getByText(/请输入非负金额/)).toHaveCount(2)
  await expect(form.getByText(/请输入完整的 HTTP/)).toBeVisible()
  await page.route("**/images/missing.jpg", (route) =>
    route.fulfill({ status: 404 }),
  )
  await form
    .getByLabel("主图 URL")
    .fill(new URL("/images/missing.jpg", page.url()).href)
  await expect(form.getByText("图片加载失败")).toBeVisible()
  await expect(form.getByAltText("商品主图预览")).toHaveAttribute(
    "src",
    "/images/product-placeholder.webp",
  )
})

test("The product list can be retried after a server error", async ({
  page,
}) => {
  let unavailable = true
  await page.route(
    (url) => url.pathname.endsWith("/products/"),
    (route) =>
      unavailable ? route.fulfill({ status: 503 }) : route.continue(),
  )
  await page.goto("/products")
  await expect(page.getByRole("alert")).toContainText("请求失败")
  unavailable = false
  await button(page, "重试").click()
  await expect(
    page
      .getByText("商品库暂无商品")
      .or(page.getByRole("table", { name: "商品列表" })),
  ).toBeVisible()
})

test("Filter 101 products, page past 100 and recover a stale status", async ({
  page,
}) => {
  test.setTimeout(90_000)
  const options = await adminApiOptions()
  const prefix = `杯%_${crypto.randomUUID().slice(0, 8)}`
  const ids: string[] = []
  try {
    for (let i = 0; i < 101; i++) {
      const { data: product } = await ProductsService.createProduct({
        ...options,
        body: {
          name: `${prefix}-${i}`,
          category: "杯具",
          source_platform: "1688",
          cost_price: "0.00",
          sale_price: "9999999999.99",
        },
      })
      ids.push(product.id)
    }
    await page.goto("/products")
    await page.getByLabel("商品名称", { exact: true }).fill(` ${prefix} `)
    await page.getByLabel("类目", { exact: true }).fill(" 杯具 ")
    await page.getByLabel("来源平台", { exact: true }).fill("1688")
    const request = page.waitForRequest((r) =>
      r.url().includes("status=pending_review"),
    )
    await button(page, "待审核").click()
    expect(
      Object.fromEntries(new URL((await request).url()).searchParams),
    ).toEqual({
      q: prefix,
      category: "杯具",
      source_platform: "1688",
      status: "pending_review",
      skip: "0",
      limit: "20",
    })
    await expect(page.getByText("共 101 件商品")).toBeVisible()
    const names = new Set<string>()
    const rows = page.getByRole("row").filter({ hasText: prefix })
    for (let i = 1; i <= 6; i++) {
      await expect(page.getByText(`${i} / 6`, { exact: true })).toBeVisible()
      await expect(rows).toHaveCount(i === 6 ? 1 : 20)
      for (const name of await rows
        .getByRole("button", { name: new RegExp(prefix) })
        .allTextContents())
        names.add(name)
      if (i < 6) await button(page, "下一页").click()
    }
    expect(names.size).toBe(101)
    await expect(button(page, "下一页")).toBeDisabled()
    await ProductsService.updateProductStatus({
      ...options,
      path: { id: ids[0] },
      body: { status: "approved" },
    })
    await button(rows, "审核通过").click()
    await expect(page.getByText(/商品状态已变更/)).toBeVisible()
    await expect(page.getByText("5 / 5")).toBeVisible()
    await button(page, "已审核").click()
    await expect(page.getByText("1 / 1")).toBeVisible()
    await expect(rows).toContainText(`${prefix}-0`)
    await button(page, "已上架").click()
    await expect(page.getByText("没有匹配的商品")).toBeVisible()
  } finally {
    for (const id of ids)
      await ProductsService.deleteProduct({ ...options, path: { id } })
  }
})
