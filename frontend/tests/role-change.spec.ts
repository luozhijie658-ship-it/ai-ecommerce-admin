import { expect, type Page, test } from "@playwright/test"
import type { ProductPublic, QueueEntry, UserPublic } from "../src/client"

test.use({ storageState: { cookies: [], origins: [] } })

const user: UserPublic = {
  id: "531bada1-b765-464e-8889-c52edf006705",
  email: "reviewer@example.com",
  role: "admin",
}
const product: ProductPublic = {
  id: "283127d1-3eb8-4af6-9ec5-e728312deefa",
  name: "马克杯",
  category: "杯具",
  source_platform: "1688",
  cost_price: "12.50",
  sale_price: "29.90",
  status: "pending_review",
  version: 1,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
}

async function denyReview(page: Page, session: "operator" | "expired") {
  let denied = false
  let rechecks = 0
  const forbidden = { status: 403, json: { detail: "Forbidden" } }
  await page.route("**/api/v1/users/me", (route) => {
    if (!denied) return route.fulfill({ json: user })
    rechecks++
    return route.fulfill(
      session === "expired" ? forbidden : { json: { ...user, role: session } },
    )
  })
  const entry: QueueEntry = {
    product_id: product.id,
    product_version: product.version,
    name: product.name,
    sale_price: product.sale_price,
    submitted_at: product.created_at,
    submitted_by: user.id,
    queue_id: crypto.randomUUID(),
    comparison: {
      provider: "mock",
      run_id: null,
      run_status: null,
      refreshed_at: null,
      active_run_id: null,
      has_anomaly: false,
    },
  }
  const base = `**/api/v1/products/${product.id}`
  await page.route(base, (route) => route.fulfill({ json: product }))
  await page.route(`${base}/comparison/`, (route) =>
    route.fulfill({
      json: {
        ...entry.comparison,
        product_id: product.id,
        sale_price: product.sale_price,
        quotes: [],
      },
    }),
  )
  await page.route(
    (url) => url.pathname === "/api/v1/reviews/queue/",
    (route) => route.fulfill({ json: { data: [entry], count: 1 } }),
  )
  await page.route(`${base}/reviews/`, (route) => {
    expect(route.request().method()).toBe("POST")
    expect(route.request().postDataJSON()).toEqual({
      queue_id: entry.queue_id,
      expected_version: 1,
      decision: "approved",
    })
    denied = true
    return route.fulfill(forbidden)
  })

  await page.addInitScript(() => {
    if (location.pathname === "/reviews") {
      localStorage.setItem("access_token", "mock-token")
    }
  })
  await page.goto("/reviews")
  await expect(page.getByRole("link", { name: "Admin" })).toBeVisible()
  await page.getByRole("button", { name: "审核", exact: true }).click()
  await page.getByRole("button", { name: "审核通过" }).click()
  return () => rechecks
}

test("A denied review refreshes permissions and keeps the operator signed in", async ({
  page,
}) => {
  const rechecks = await denyReview(page, "operator")
  await expect(page.getByText("没有权限执行此操作")).toBeVisible()
  await expect(page).toHaveURL("/reviews")
  await expect(page.getByRole("button", { name: "查看详情" })).toBeVisible()
  await expect(page.getByRole("link", { name: "Admin" })).toHaveCount(0)
  await expect(
    page.getByRole("button", { name: /^审核$|审核通过|驳回/ }),
  ).toHaveCount(0)
  expect(await page.evaluate(() => localStorage.getItem("access_token"))).toBe(
    "mock-token",
  )
  expect(rechecks()).toBe(1)
})

test("A 403 on the session recheck logs out without retrying", async ({
  page,
}) => {
  const rechecks = await denyReview(page, "expired")
  await expect(page).toHaveURL("/login")
  await expect(page.getByRole("button", { name: "Log In" })).toBeVisible()
  expect(
    await page.evaluate(() => localStorage.getItem("access_token")),
  ).toBeNull()
  expect(rechecks()).toBe(1)
})

test("Losing admin access while loading users returns to the dashboard", async ({
  page,
}) => {
  let admin = true
  await page.route("**/api/v1/users/me", (route) =>
    route.fulfill({
      json: { ...user, role: admin ? "admin" : "operator" },
    }),
  )
  await page.route(
    (url) => url.pathname === "/api/v1/users/",
    (route) => {
      admin = false
      return route.fulfill({ status: 403, json: { detail: "Forbidden" } })
    },
  )
  await page.addInitScript(() =>
    localStorage.setItem("access_token", "mock-token"),
  )
  await page.goto("/admin")
  await expect(page).toHaveURL("/")
  await expect(page.getByRole("link", { name: "Admin" })).toHaveCount(0)
  await expect(page.getByTestId("user-menu")).toBeVisible()
})
