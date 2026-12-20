import { expect, type Page } from "@playwright/test"
import {
  ProductsService,
  type SessionPublic,
  SupportService,
  type Turn,
} from "../src/client"
import { firstSuperuser, firstSuperuserPassword } from "./config"
import { button, test } from "./utils/automation"
import { logOutUser } from "./utils/user"

test.skip(
  process.env.PLAYWRIGHT_ISOLATED_DB !== "1",
  "Support sessions and citation history require a disposable database",
)

const handoff = "知识库未覆盖，建议转人工客服"
const messages = (page: Page) => page.getByTestId("support-message")
const input = (page: Page) => page.getByRole("textbox", { name: "买家提问" })

async function createSession(page: Page, title: string) {
  await button(page, "新建会话").click()
  const dialog = page.getByRole("dialog")
  await dialog.getByLabel("会话标题").fill(title)
  const posted = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" && r.url().endsWith("/support/sessions"),
  )
  await button(dialog, "创建").click()
  const result = await posted
  expect(result.status()).toBe(201)
  const session: SessionPublic = await result.json()
  await expect(dialog).toBeHidden()
  await expect(page.getByRole("button", { name: title })).toBeVisible()
  await expect(input(page)).toBeEditable()
  return session.id
}

async function send(page: Page, id: string, question: string) {
  await input(page).fill(question)
  const posted = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith(`/sessions/${id}/messages`),
  )
  await button(page, "发送").click()
  const response = await posted
  expect(response.status()).toBe(200)
  const turn: Turn = await response.json()
  await expect(input(page)).toHaveValue("")
  await expect(messages(page).last()).toContainText(turn.answer.content)
  return turn
}

test("Operator can switch private chats and revisit multiple source snapshots after changes", async ({
  operator,
  api,
}) => {
  test.setTimeout(60_000)
  const name = `客服茶杯-${crypto.randomUUID().slice(0, 8)}`
  const { data: product } = await ProductsService.createProduct({
    ...api,
    body: {
      name,
      category: "杯具",
      cost_price: "12.50",
      sale_price: "26.90",
      source_platform: "1688",
    },
  })
  const { data: doc } = await SupportService.createDocument({
    ...api,
    body: {
      kind: "policy",
      title: "发货时间",
      body: "普通订单付款后 48 小时内发货。预售商品按商品页标注的日期发货。",
    },
  })
  await operator.getByRole("link", { name: "AI 智能客服" }).click()
  await expect(operator).toHaveURL("/support")
  await expect(
    operator.getByRole("heading", { name: "AI 智能客服" }),
  ).toBeVisible()
  const id = await createSession(operator, name)
  await button(operator, "选择商品").click()
  const picker = operator.getByRole("dialog")
  await picker.getByRole("textbox", { name: "商品名称" }).fill(name)
  await button(picker, "搜索").click()
  await picker.getByRole("button", { name }).click()
  await expect(picker).toBeHidden()

  const question = "这件商品的售价和可售库存是多少？普通订单发货时间？"
  const turn = await send(operator, id, question)
  expect(turn.question.product_id).toBe(product.id)
  expect(turn.answer.citations).toHaveLength(2)
  const history = messages(operator)
  const reply = history.nth(1)
  await expect(reply.getByText("模拟", { exact: true })).toBeVisible()
  const sources = reply.getByTestId("support-citation")
  const productSource = sources.filter({ hasText: product.id })
  const policySource = sources.filter({ hasText: doc.title })
  await expect(sources).toHaveCount(2)
  await expect(productSource).toContainText(name)
  await expect(productSource).toContainText("sale_price=26.90")
  await expect(policySource).toContainText(doc.body)
  await expect(reply).not.toContainText("12.50")

  const unknown = "拆封后能无条件退货吗？"
  const second = await send(operator, id, unknown)
  expect(second.answer.outcome).toBe("handoff")
  await expect(history).toContainText([
    question,
    turn.answer.content,
    unknown,
    handoff,
  ])
  await expect(
    history.last().getByText("建议转人工", { exact: true }),
  ).toBeVisible()
  await expect(history.last().getByTestId("support-citation")).toHaveCount(0)

  await operator.setViewportSize({ width: 390, height: 844 })
  await expect(history.last()).toBeInViewport()
  expect(
    await operator.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390)
  await operator.setViewportSize({ width: 1366, height: 900 })

  await createSession(operator, "其他咨询")
  await expect(history).toHaveCount(0)
  await SupportService.deleteDocument({
    ...api,
    path: { document_id: doc.id },
    query: { expected_version: doc.version },
  })
  await ProductsService.updateProduct({
    ...api,
    path: { id: product.id },
    body: { sale_price: "35.80" },
  })
  await operator.reload()
  await operator.getByRole("button", { name }).click()
  await expect(history).toHaveCount(4)
  await expect(productSource).toContainText("sale_price=26.90")
  await expect(policySource).toContainText(doc.body)
  await expect(history.last()).toContainText(handoff)

  // Change accounts without a full reload so any cached private chat would leak.
  await logOutUser(operator)
  await operator.getByTestId("email-input").fill(firstSuperuser)
  await operator.getByTestId("password-input").fill(firstSuperuserPassword)
  await button(operator, "Log In").click()
  await operator.getByRole("link", { name: "AI 智能客服" }).click()
  await createSession(operator, `管理员咨询-${name.slice(-8)}`)
  await expect(operator.getByRole("button", { name })).toHaveCount(0)
  await expect(history).toHaveCount(0)
})

test("Admin can page through sessions and read history in question-answer order", async ({
  page,
  api,
}) => {
  const title = `分页咨询-${crypto.randomUUID().slice(0, 8)}`
  const { data } = await SupportService.createSession({
    ...api,
    body: { title },
  })
  const rows: string[] = []
  for (let i = 1; i <= 6; i++) {
    const question = `未收录的咨询第${i}条`
    const { data: turn } = await SupportService.sendQuestion({
      ...api,
      headers: { "Idempotency-Key": crypto.randomUUID() },
      path: { session_id: data.id },
      body: { question },
    })
    rows.push(question, turn.answer.content)
  }
  for (let i = 1; i <= 10; i++) {
    await SupportService.createSession({
      ...api,
      body: { title: `新咨询 ${i}` },
    })
  }

  await page.goto("/support")
  const session = page.getByRole("button", { name: title })
  const sessionsNav = page.getByRole("navigation", { name: "会话分页" })
  await expect(button(sessionsNav, "下一页")).toBeEnabled()
  await expect(session).toHaveCount(0)
  await button(sessionsNav, "下一页").click()
  await session.click()
  const history = messages(page)
  const nav = page.getByRole("navigation", { name: "消息分页" })
  await expect(history).toHaveCount(2)
  await expect(history).toContainText(rows.slice(10))
  await button(nav, "上一页").click()
  await expect(history).toHaveCount(10)
  await expect(history).toContainText(rows.slice(0, 10))
  await button(nav, "下一页").click()
  await expect(history).toHaveCount(2)
  await expect(history).toContainText(rows.slice(10))
})

test("Retry after losing a reply reuses its request key and stores exactly one turn", async ({
  page,
  api,
}) => {
  await page.goto("/support")
  const id = await createSession(
    page,
    `回执重发-${crypto.randomUUID().slice(0, 8)}`,
  )
  const question = "未收录的主题"
  const keys: string[] = []
  await page.route(
    `**/api/v1/support/sessions/${id}/messages`,
    async (route) => {
      const request = route.request()
      if (request.method() !== "POST") return route.continue()
      expect(request.postDataJSON().question).toBe(question)
      keys.push(request.headers()["idempotency-key"])
      if (keys.length === 1) {
        expect((await route.fetch()).status()).toBe(200)
        return route.abort()
      }
      return route.continue()
    },
  )
  await input(page).fill(question)
  await button(page, "发送").click()
  await expect(page.getByText(/无法连接/)).toBeVisible()
  await expect(input(page)).toHaveValue(question)
  await button(page, "发送").click()
  await expect(messages(page)).toContainText([question, handoff])
  expect(keys).toHaveLength(2)
  expect(keys[0]).toBeTruthy()
  expect(keys[0]).toBe(keys[1])
  const { data } = await SupportService.readMessages({
    ...api,
    path: { session_id: id },
  })
  expect(data.count).toBe(2)
})

test("A conflicting request refreshes history before resending the draft with a new key", async ({
  page,
  api,
}) => {
  await page.goto("/support")
  const id = await createSession(
    page,
    `会话冲突-${crypto.randomUUID().slice(0, 8)}`,
  )
  const pending = "我的待发问题"
  const previous = "另一窗口的问题"
  const keys: string[] = []
  await page.route(
    `**/api/v1/support/sessions/${id}/messages`,
    async (route) => {
      const request = route.request()
      if (request.method() !== "POST") return route.continue()
      keys.push(request.headers()["idempotency-key"])
      if (keys.length === 1) {
        // Claim the key with different content so the server itself returns 409.
        await SupportService.sendQuestion({
          ...api,
          path: { session_id: id },
          headers: { "Idempotency-Key": keys[0] },
          body: { question: previous },
        })
      }
      return route.continue()
    },
  )
  const conflict = page.waitForResponse(
    (r) =>
      r.url().endsWith(`/sessions/${id}/messages`) &&
      r.request().method() === "POST",
  )
  await input(page).fill(pending)
  await button(page, "发送").click()
  expect((await conflict).status()).toBe(409)
  await expect(messages(page)).toContainText([previous, handoff])
  await expect(input(page)).toHaveValue(pending)
  await button(page, "发送").click()
  await expect(messages(page)).toContainText([
    previous,
    handoff,
    pending,
    handoff,
  ])
  expect(keys).toHaveLength(2)
  expect(keys[1]).not.toBe(keys[0])
})
