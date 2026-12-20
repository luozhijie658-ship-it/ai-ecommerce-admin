import { expect, type Page } from "@playwright/test"
import {
  ComparisonService,
  ProductsService,
  ReviewsService,
} from "../src/client"
import { button, test } from "./utils/automation"

const fields = {
  category: "杯具",
  source_platform: "1688",
  cost_price: "12.50",
  sale_price: "29.90",
}

const row = (page: Page, name: string) =>
  page.getByRole("row").filter({ hasText: name })

const posted = (page: Page, path: string) =>
  page.waitForResponse(
    (response) =>
      response.request().method() === "POST" && response.url().endsWith(path),
  )

test("Reviewers see live price alerts, operators revise a rejection, and both can read the history", async ({
  page,
  operator,
  api,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Review records survive product deletion. Run with an isolated database and mock worker.",
  )
  test.setTimeout(60_000)
  const name = `审核杯 ${crypto.randomUUID().slice(0, 8)}`
  const { data: product } = await ProductsService.createProduct({
    ...api,
    body: { ...fields, name },
  })
  const id = product.id
  const path = { product_id: id }
  const url = `/reviews?productId=${id}`
  const dialog = page.getByRole("dialog")
  const view = operator.getByRole("dialog")
  const reason = "售价高于竞品，请核实同款报价。"
  const approval = "价格已核对，同意上架。"
  let deleted = false
  try {
    await ComparisonService.createTarget({
      ...api,
      path,
      body: { platform: "taobao", external_sku: "tb-cup-1" },
    })
    await ComparisonService.refreshComparison({ ...api, path })
    await operator.goto(url)
    const queueRow = row(operator, name)
    await expect(queueRow).toContainText("低价预警 ≥10%", { timeout: 12_000 })
    await expect(queueRow).toContainText("+¥5.00")
    await expect(queueRow).toContainText("+20.08%")
    await expect(button(queueRow, "审核")).toHaveCount(0)
    await button(queueRow, "查看详情").click()
    await expect(view).toContainText("tb-cup-1")
    await expect(
      view.getByRole("button", { name: /审核通过|驳回/ }),
    ).toHaveCount(0)
    await expect(view.getByLabel("审核意见")).toHaveCount(0)

    await page.goto(url)
    const entry = row(page, name)
    await button(entry, "审核").click()
    await expect(dialog).toContainText("¥24.90")
    const comment = dialog.getByLabel("审核意见")
    const reject = button(dialog, "驳回")
    await expect(reject).toBeDisabled()
    await comment.fill("   ")
    await expect(reject).toBeDisabled()
    await expect(comment).toHaveAttribute("maxlength", "500")
    await comment.fill(`  ${reason}  `)
    const rejection = posted(page, `/products/${id}/reviews/`)
    await reject.click()
    const rejected = await rejection
    expect(rejected.status()).toBe(200)
    expect(rejected.request().postDataJSON()).toEqual({
      queue_id: expect.any(String),
      expected_version: 1,
      decision: "rejected",
      comment: reason,
    })
    await expect(entry).toHaveCount(0)

    await operator.goto("/products")
    await operator.getByLabel("商品名称", { exact: true }).fill(name)
    await button(operator, "已驳回").click()
    const productRow = row(operator, name)
    await expect(productRow).toContainText(reason)
    await expect(button(productRow, "提交重审")).toBeDisabled()
    await expect(button(productRow, "上架")).toHaveCount(0)
    await button(productRow, name).click()
    await expect(view).toContainText(reason)
    await operator.keyboard.press("Escape")
    await button(productRow, "编辑").click()
    await view.getByLabel("售价").fill("29.9")
    await button(view, "暂存修改").click()
    await expect(view.getByRole("alert")).toContainText("商品资料没有实际变化")
    await view.getByLabel("售价").fill("26.90")
    await button(view, "暂存修改").click()
    await expect(productRow).toContainText("¥26.90")
    await expect(productRow).toContainText("已驳回")
    await expect(productRow).toContainText(reason)
    const submit = posted(operator, `/products/${id}/submit-review`)
    await button(productRow, "提交重审").click()
    const resubmitted = await submit
    expect(resubmitted.status()).toBe(200)
    expect(resubmitted.request().postDataJSON()).toEqual({
      expected_version: 3,
    })
    await expect(productRow).toHaveCount(0)

    await button(page, "刷新队列").click()
    await expect(entry).toContainText("+8.03%")
    await expect(entry).not.toContainText("低价预警")
    await button(entry, "审核").click()
    await dialog.getByRole("tab", { name: "审核历史" }).click()
    await expect(dialog).toContainText(reason)
    await comment.fill(approval)
    const approve = posted(page, `/products/${id}/reviews/`)
    await button(dialog, "审核通过").click()
    expect(await (await approve).json()).toMatchObject({
      status: "approved",
      version: 5,
      review: { product_version: 4, comment: approval },
    })
    await expect(entry).toHaveCount(0)
    await button(operator, "已通过").click()
    await button(productRow, name).click()
    await view.getByRole("tab", { name: "审核历史" }).click()
    const records = view
      .getByRole("list", { name: "审核记录" })
      .getByRole("listitem")
    await expect(records).toHaveCount(2)
    await expect(records.first()).toContainText(approval)
    await expect(records.last()).toContainText(reason)
    await view.getByRole("combobox", { name: "审核结果" }).click()
    await operator.getByRole("option", { name: "已驳回" }).click()
    await expect(records).toHaveCount(1)
    await expect(records).toContainText(reason)

    await ProductsService.deleteProduct({ ...api, path: { id } })
    deleted = true
    await button(page, "审核历史").click()
    await expect(dialog).toContainText(approval)
    await expect(dialog).toContainText(reason)
  } finally {
    if (!deleted) await ProductsService.deleteProduct({ ...api, path: { id } })
  }
})

test("A saved draft restored to its rejected values cannot be submitted again", async ({
  operator,
  api,
}) => {
  test.skip(
    process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
    "Review records survive product deletion.",
  )
  const name = `还原商品 ${crypto.randomUUID().slice(0, 8)}`
  const {
    data: { id },
  } = await ProductsService.createProduct({
    ...api,
    body: { ...fields, name },
  })
  try {
    const { data: queue } = await ReviewsService.readReviewQueue({
      ...api,
      query: { product_id: id },
    })
    await ReviewsService.decideReview({
      ...api,
      path: { product_id: id },
      body: {
        queue_id: queue.data[0].queue_id,
        expected_version: queue.data[0].product_version,
        decision: "rejected",
        comment: "请核实售价",
      },
    })
    for (const sale_price of ["28.90", fields.sale_price]) {
      await ProductsService.updateProduct({
        ...api,
        path: { id },
        body: { sale_price },
      })
    }
    await operator.goto("/products")
    await operator.getByLabel("商品名称", { exact: true }).fill(name)
    await button(operator, "已驳回").click()
    const productRow = row(operator, name)
    const submit = posted(operator, `/products/${id}/submit-review`)
    await button(productRow, "提交重审").click()
    expect((await submit).status()).toBe(409)
    await expect(
      operator.getByText("请根据驳回意见修改商品资料后再提交"),
    ).toBeVisible()
    await expect(productRow).toContainText("请核实售价")
    await expect(productRow).toContainText("已驳回")
  } finally {
    await ProductsService.deleteProduct({ ...api, path: { id } })
  }
})

test("A stale queue or concurrent edit cannot approve a new version", async ({
  page,
  api,
}) => {
  const name = `版本冲突 ${crypto.randomUUID().slice(0, 8)}`
  const {
    data: { id },
  } = await ProductsService.createProduct({
    ...api,
    body: { ...fields, name },
  })
  const path = { id }
  try {
    await page.goto(`/reviews?productId=${id}`)
    const entry = row(page, name)
    await expect(entry).toContainText("暂无有效报价")
    await ProductsService.updateProduct({
      ...api,
      path,
      body: { sale_price: "28.90" },
    })
    await button(entry, "审核").click()
    const dialog = page.getByRole("dialog")
    await expect(dialog).toContainText("商品资料或状态已变化")
    await expect(button(dialog, "审核通过")).toHaveCount(0)
    await button(dialog, "返回队列").click()
    await expect(entry).toContainText("¥28.90")
    await button(entry, "审核").click()
    await expect(button(dialog, "审核通过")).toBeEnabled()
    await ProductsService.updateProduct({
      ...api,
      path,
      body: { sale_price: "27.90" },
    })
    const decision = posted(page, `/products/${id}/reviews/`)
    await button(dialog, "审核通过").click()
    expect((await decision).status()).toBe(409)
    await expect(dialog).not.toBeVisible()
    await expect(entry).toContainText("¥27.90")
    const { data } = await ReviewsService.readReviewHistory({
      ...api,
      path: { product_id: id },
    })
    expect(data.count).toBe(0)
  } finally {
    await ProductsService.deleteProduct({ ...api, path })
  }
})

test("Filter the review queue, page oldest first and reset pagination", async ({
  page,
  api,
}) => {
  const prefix = `队列%_${crypto.randomUUID().slice(0, 8)}`
  const ids: string[] = []
  try {
    for (let i = 0; i < 11; i++) {
      const { data } = await ProductsService.createProduct({
        ...api,
        body: { ...fields, name: `${prefix}-${i}` },
      })
      ids.push(data.id)
    }
    await page.goto("/")
    await page.getByRole("link", { name: "人工审核" }).click()
    await page.getByLabel("商品名称", { exact: true }).fill(` ${prefix} `)
    await page.getByLabel("类目", { exact: true }).fill(fields.category)
    await page
      .getByLabel("来源平台", { exact: true })
      .fill(fields.source_platform)
    const filtered = page.waitForRequest((request) => {
      const url = new URL(request.url())
      return (
        url.pathname.endsWith("/reviews/queue/") &&
        url.searchParams.get("q") === prefix
      )
    })
    await button(page, "搜索").click()
    expect(
      Object.fromEntries(new URL((await filtered).url()).searchParams),
    ).toEqual({
      q: prefix,
      category: fields.category,
      source_platform: fields.source_platform,
      skip: "0",
      limit: "10",
    })
    const rows = row(page, prefix)
    await expect(rows).toHaveCount(10)
    await expect(rows.first()).toContainText(`${prefix}-0`)
    await page.setViewportSize({ width: 390, height: 844 })
    await button(page, "下一页").click()
    await expect(rows).toHaveCount(1)
    await expect(rows).toContainText(`${prefix}-10`)
    await page.getByLabel("商品 ID", { exact: true }).fill(ids[0])
    await button(page, "搜索").click()
    await expect(rows).toContainText(`${prefix}-0`)
    await expect(page.getByText("1 / 1", { exact: true })).toBeVisible()
  } finally {
    for (const id of ids)
      await ProductsService.deleteProduct({ ...api, path: { id } })
  }
})
