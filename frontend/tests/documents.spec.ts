import { expect, type Page } from "@playwright/test"
import { SupportService } from "../src/client"
import { button, test } from "./utils/automation"

test.skip(
  process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
  "Use disposable documents and search indexes",
)

const row = (page: Page, text: string) =>
  page.getByRole("row").filter({ hasText: text })

test("Admin manages indexed policies and FAQs, operator searches and reads the full text", async ({
  page,
  operator,
}) => {
  const title = `换货规则-${crypto.randomUUID()}`
  const body = "申请换货时请提交购买凭证。"
  await page.goto("/")
  await page.getByRole("link", { name: "知识库管理" }).click()
  await expect(page).toHaveURL("/support/documents")
  const dialog = page.getByRole("dialog")
  await button(page, "新增文档").click()
  await dialog.getByLabel("文档标题").fill(title)
  await dialog.getByLabel("正文").fill("   ")
  await expect(button(dialog, "保存文档")).toBeDisabled()
  await dialog.getByLabel("正文").fill("换".repeat(401))
  await button(dialog, "保存文档").click()
  const doc = row(page, title)
  await expect(doc).toContainText("平台规则")
  await expect(doc).toContainText("版本 1")
  await expect(doc).toContainText("已分块 · 2 块")

  await button(doc, "编辑").click()
  await dialog.getByRole("combobox").click()
  await page.getByRole("option", { name: "售后常见问题" }).click()
  await dialog.getByLabel("正文").fill(body)
  await button(dialog, "保存文档").click()
  await expect(doc).toContainText("售后常见问题")
  await expect(doc).toContainText("版本 2")
  await expect(doc).toContainText("已分块 · 1 块")

  await operator.getByRole("link", { name: "知识库管理" }).click()
  await expect(operator.getByText("只读", { exact: true })).toBeVisible()
  await operator.getByLabel("搜索文档标题或正文").fill("提交购买凭证")
  await button(operator, "搜索").click()
  const filter = operator.getByRole("combobox", { name: "文档类型" })
  await filter.click()
  await operator.getByRole("option", { name: "平台规则" }).click()
  await expect(operator.getByText("暂无符合条件的文档")).toBeVisible()
  await filter.click()
  await operator.getByRole("option", { name: "售后常见问题" }).click()
  await expect(row(operator, title)).toBeVisible()
  for (const label of ["新增文档", "编辑", "删除"]) {
    await expect(button(operator, label)).toHaveCount(0)
  }
  await button(row(operator, title), "查看全文").click()
  await expect(operator.getByRole("dialog")).toContainText(body)
  await expect(operator.getByRole("dialog").getByRole("textbox")).toHaveCount(0)

  await button(doc, "删除").click()
  await button(dialog, "确认删除").click()
  await expect(dialog).toBeHidden()
  await expect(doc).toHaveCount(0)
})

test("Stale edits preserve the draft and stale deletion cannot remove a newer version", async ({
  page,
  api,
}) => {
  const title = `并发修改-${crypto.randomUUID()}`
  const { data } = await SupportService.createDocument({
    ...api,
    body: { title, kind: "faq", body: "第一版" },
  })
  const path = { document_id: data.id }
  const doc = row(page, title)
  const dialog = page.getByRole("dialog")
  await page.goto("/support/documents")
  await button(doc, "编辑").click()
  const text = dialog.getByLabel("正文")
  await expect(text).toHaveValue("第一版")
  await text.fill("待合并的草稿")
  await SupportService.updateDocument({
    ...api,
    path,
    body: { expected_version: 1, body: "第二版" },
  })
  await button(dialog, "保存文档").click()
  await expect(dialog.getByRole("alert")).toContainText("文档已更新")
  await expect(text).toHaveValue("待合并的草稿")
  await button(dialog, "放弃草稿并加载最新版本").click()
  await expect(text).toHaveValue("第二版")
  await button(dialog, "取消").click()
  await expect(doc).toContainText("版本 2")
  await button(doc, "删除").click()
  await SupportService.updateDocument({
    ...api,
    path,
    body: { expected_version: 2, body: "第三版" },
  })
  await button(dialog, "确认删除").click()
  await expect(dialog.getByRole("alert")).toContainText("文档已更新")
  await button(dialog, "取消").click()
  await expect(doc).toContainText("版本 3")
  await SupportService.deleteDocument({
    ...api,
    path,
    query: { expected_version: 3 },
  })
})

test("Document pages use server counts, reset on search and fit mobile widths", async ({
  page,
  api,
}) => {
  const prefix = `文档分页-${crypto.randomUUID()}`
  const ids: string[] = []
  for (let i = 0; i < 11; i++) {
    const { data } = await SupportService.createDocument({
      ...api,
      body: { title: `${prefix}-${i}`, kind: "policy", body: "换货须知" },
    })
    ids.push(data.id)
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto("/support/documents")
  const search = page.getByLabel("搜索文档标题或正文")
  await search.fill(prefix)
  await button(page, "搜索").click()
  const nav = page.getByRole("navigation", { name: "知识文档分页" })
  await expect(nav).toContainText("共 11 条")
  await button(nav, "下一页").click()
  await expect(row(page, `${prefix}-0`)).toBeVisible()
  await expect(nav).toContainText("2 / 2")
  await search.fill(`${prefix}-10`)
  await button(page, "搜索").click()
  await expect(row(page, `${prefix}-10`)).toBeVisible()
  await expect(nav).toContainText("1 / 1")
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390)
  for (const id of ids) {
    await SupportService.deleteDocument({
      ...api,
      path: { document_id: id },
      query: { expected_version: 1 },
    })
  }
})
