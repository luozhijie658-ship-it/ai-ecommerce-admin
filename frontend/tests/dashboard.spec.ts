import { expect, type Page } from "@playwright/test"
import {
  DashboardService,
  type app__dashboard__Summary as DashboardSummary,
} from "../src/client"
import { button, test } from "./utils/automation"

const summary = (page: Page) => page.getByRole("region", { name: "经营汇总" })
const trend = (page: Page) => page.getByRole("region", { name: "订单趋势" })

test("Branded navigation groups business tools and reserves governance for admins", async ({
  page,
  operator,
}) => {
  await page.goto("/")
  const common = {
    经营总览: ["经营数据看板"],
    商品运营: ["商品库管理", "自动选品", "自动比价", "人工审核", "自动上架"],
    交易与自动化: ["库存管理", "订单管理", "影刀 RPA"],
    "AI 客服中心": ["AI 智能客服", "知识库管理"],
  }
  for (const viewer of [page, operator]) {
    await expect(viewer).toHaveTitle(/智选商枢 · AI 电商中台/)
    await expect(
      viewer.locator('[data-sidebar="header"]').getByRole("link"),
    ).toHaveAccessibleName("智选商枢 · AI 电商中台")
    const menu = viewer.getByRole("navigation", { name: "主导航" })
    const groups =
      viewer === page
        ? { ...common, 系统治理: ["审计日志", "用户与权限"] }
        : common
    await expect(menu.locator('[data-sidebar="group-label"]')).toHaveText(
      Object.keys(groups),
    )
    for (const [label, links] of Object.entries(groups)) {
      const group = menu
        .locator('[data-sidebar="group"]')
        .filter({ has: viewer.getByText(label, { exact: true }) })
      await expect(group.getByRole("link")).toHaveText(links)
    }
    await expect(menu.locator('a[href="/items"]')).toHaveCount(0)
  }
  await expect(
    operator.getByRole("link", { name: /审计日志|用户与权限/ }),
  ).toHaveCount(0)

  await operator.setViewportSize({ width: 390, height: 844 })
  const toggle = button(operator, "切换侧边栏")
  await expect(toggle).toHaveAttribute("aria-expanded", "false")
  await toggle.click()
  const drawer = operator.getByRole("navigation", { name: "主导航" })
  await drawer.getByRole("link", { name: "商品库管理" }).click()
  await expect(operator).toHaveURL("/products")
  await expect(drawer).toBeHidden()
})

test("Dashboard shortcuts open the review queue, stock alerts and AI support", async ({
  page,
}) => {
  for (const [name, url] of [
    ["待审核", "/reviews"],
    ["低库存告警", "/inventory?tab=alerts"],
    ["AI 客服", "/support"],
  ]) {
    await page.goto("/")
    await page.getByRole("link", { name, exact: true }).click()
    await expect(page).toHaveURL(url)
    if (name === "低库存告警") {
      await expect(page.getByRole("tab", { name })).toHaveAttribute(
        "aria-selected",
        "true",
      )
    }
  }
})

test("Trend tooltip follows the pointer and refresh keeps the selected range", async ({
  page,
}) => {
  await page.goto("/")
  const chart = trend(page)
  const range = button(chart, "近 30 天")
  await range.click()
  const days = chart.getByRole("radio")
  await expect(days).toHaveCount(30)
  const first = days.first()
  const date = (await first.getAttribute("aria-label"))?.split("，")[0]
  expect(date).toMatch(/^\d{4}-\d{2}-\d{2}$/)
  await chart.locator("label").first().hover()
  const tooltip = chart.getByRole("tooltip")
  await expect(tooltip).toContainText(date!)
  await expect(tooltip).toContainText("有效 GMV")
  await expect(first).toBeChecked()
  await first.press("Escape")
  await expect(tooltip).toBeHidden()
  const [summaryResponse, trendResponse] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.url().endsWith("/dashboard/summary") &&
        r.request().method() === "GET",
    ),
    page.waitForResponse(
      (r) =>
        r.url().endsWith("/dashboard/order-trend?days=30") &&
        r.request().method() === "GET",
    ),
    button(page, "刷新数据").click(),
  ])
  expect(summaryResponse.ok()).toBe(true)
  expect(trendResponse.ok()).toBe(true)
  await expect(range).toHaveAttribute("aria-pressed", "true")
  await expect(days).toHaveCount(30)
})

test("Both roles see team KPIs and only the trend reloads when changing its range", async ({
  api,
  page,
  operator,
}) => {
  const { data } = await DashboardService.readSummary(api)
  let summaryRequests = 0
  page.on("request", (request) => {
    if (
      request.method() === "GET" &&
      request.url().endsWith("/dashboard/summary")
    )
      summaryRequests++
  })
  await page.goto("/")
  for (const viewer of [page, operator]) {
    await expect(
      viewer.getByRole("heading", { name: "经营数据看板" }),
    ).toBeVisible()
    const panel = summary(viewer)
    await expect(panel).toContainText(`¥${data.effective_gmv}`)
    await expect(panel).toContainText(
      `提问量 ${data.support.question_count} 次`,
    )
    await expect(trend(viewer).getByRole("radio")).toHaveCount(7)
    await expect(trend(viewer)).toContainText("UTC")
  }
  const calls = summaryRequests
  expect(calls).toBeGreaterThan(0)
  const loaded = page.waitForResponse(
    (r) =>
      r.request().method() === "GET" &&
      r.url().endsWith("/dashboard/order-trend?days=30"),
  )
  await button(page, "近 30 天").click()
  const result = await (await loaded).json()
  await expect(trend(page).getByRole("radio")).toHaveCount(30)
  await expect(trend(page).getByRole("radio").first()).toHaveAccessibleName(
    new RegExp(result.start_date),
  )
  await button(page, "近 7 天").click()
  await expect(trend(page).getByRole("radio")).toHaveCount(7)
  expect(summaryRequests).toBe(calls)
})

test("Failed requests retry separately and null rates are distinct from zeroes", async ({
  page,
}) => {
  const empty: DashboardSummary = {
    as_of: "2026-12-20T10:00:00Z",
    products_by_status: {
      pending_review: 0,
      approved: 0,
      rejected: 0,
      listed: 0,
      delisted: 0,
    },
    comparison_provider: "mock",
    comparison_alert_count: 0,
    order_count: 0,
    effective_gmv: "0.00",
    low_stock_alert_count: 0,
    listing: { succeeded: 0, failed: 0, success_rate_pct: null },
    rpa: { succeeded: 0, failed: 0, success_rate_pct: null },
    support: {
      question_count: 0,
      answered_count: 0,
      handoff_count: 0,
      hit_rate_pct: null,
      handoff_rate_pct: null,
    },
  }
  let retrySummary = false
  let retryTrend = false
  await page.route("**/dashboard/summary", async (route) => {
    if (retrySummary) return route.fulfill({ json: empty })

    await route.fulfill({ status: 500, json: { detail: "汇总暂时不可用" } })
  })
  await page.route("**/dashboard/order-trend?days=7", async (route) => {
    if (retryTrend) return route.continue()

    await route.fulfill({ status: 500, json: { detail: "趋势暂时不可用" } })
  })
  await page.goto("/")
  await expect(summary(page).getByRole("alert")).toBeVisible()
  await expect(trend(page).getByRole("alert")).toBeVisible()
  await expect(summary(page)).not.toContainText("¥0.00")
  retrySummary = true
  await button(summary(page), "重试").click()
  await expect(summary(page)).toContainText("¥0.00")
  await expect(summary(page).getByText("—", { exact: true })).toHaveCount(4)
  await expect(trend(page).getByRole("alert")).toBeVisible()
  retryTrend = true
  await button(trend(page), "重试").click()
  await expect(trend(page).getByRole("radio")).toHaveCount(7)
  await expect(summary(page).getByText("—", { exact: true })).toHaveCount(4)
})

test.describe("UTC chart at phone width", () => {
  test.use({
    timezoneId: "America/Los_Angeles",
    viewport: { width: 390, height: 844 },
  })
  test("A day without orders stays on its original date, adjacent amounts remain precise", async ({
    page,
  }) => {
    const days = Array.from({ length: 7 }, (_, i) => ({
      date: `2026-12-${14 + i}`,
      order_count: i === 0 ? 2 : 0,
      effective_gmv: i === 0 ? "59.80" : "0.00",
    }))
    await page.route("**/dashboard/order-trend?days=7", (route) =>
      route.fulfill({
        json: {
          as_of: "2026-12-20T01:00:00Z",
          timezone: "UTC",
          days: 7,
          start_date: days[0].date,
          data: days,
        },
      }),
    )
    await page.goto("/")
    const panel = trend(page)
    await expect(panel).toContainText("2026-12-20 01:00:00 UTC")
    await expect(panel.getByText("12/14", { exact: true })).toBeVisible()
    await expect(panel.locator("rect")).toHaveCount(7)
    await expect(panel.locator("rect").nth(1)).toHaveAttribute("height", "0")
    const first = panel.getByRole("radio").first()
    await first.focus()
    await first.press("Space")
    await expect(panel.getByText("¥59.80", { exact: true })).toBeVisible()
    await first.press("ArrowRight")
    await expect(panel.getByText("2026-12-15", { exact: true })).toBeVisible()
    await expect(panel.getByText("¥0.00", { exact: true })).toBeVisible()
    await expect(summary(page)).toContainText("商品状态分布")
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true)
  })
})
