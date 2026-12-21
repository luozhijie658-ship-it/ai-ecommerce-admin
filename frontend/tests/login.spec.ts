import { expect, type Page, test } from "@playwright/test"
import { firstSuperuser, firstSuperuserPassword } from "./config.ts"
import { createUser } from "./utils/privateApi"
import { randomEmail, randomPassword } from "./utils/random"
import { logInUser, logOutUser } from "./utils/user"

test.use({ storageState: { cookies: [], origins: [] } })

const fillForm = async (page: Page, email: string, password: string) => {
  await page.getByTestId("email-input").fill(email)
  await page.getByTestId("password-input").fill(password)
}

const verifyInput = async (page: Page, testId: string) => {
  const input = page.getByTestId(testId)
  await expect(input).toBeVisible()
  await expect(input).toHaveText("")
  await expect(input).toBeEditable()
}

test("Inputs are visible, empty and editable", async ({ page }) => {
  await page.goto("/login")

  await expect(page).toHaveTitle("智选商枢 · AI 电商中台")
  await expect(
    page.getByText("智选商枢 · AI 电商中台", { exact: true }),
  ).toBeVisible()
  await expect(page.getByRole("heading", { name: "账号登录" })).toBeVisible()
  await verifyInput(page, "email-input")
  await verifyInput(page, "password-input")
})

test("Log In button is visible", async ({ page }) => {
  await page.goto("/login")

  await expect(page.getByRole("button", { name: "登录" })).toBeVisible()
})

test("Forgot Password link is visible", async ({ page }) => {
  await page.goto("/login")

  await expect(page.getByRole("link", { name: "忘记密码？" })).toBeVisible()
})

test("Log in with valid email and password ", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "登录" }).click()

  await page.waitForURL("/")

  await expect(
    page.getByRole("heading", { name: "经营数据看板" }),
  ).toBeVisible()
})

test("Log in with invalid email", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, "invalidemail", firstSuperuserPassword)
  await page.getByRole("button", { name: "登录" }).click()

  await expect(page.getByText("请输入有效的邮箱地址")).toBeVisible()
})

test("Switching to operator removes admin access", async ({ page }) => {
  const email = randomEmail()
  const password = randomPassword()
  await createUser({ email, password })

  const admin = page.getByRole("link", { name: "用户与权限", exact: true })
  const products = page.getByRole("link", { name: "商品库管理" })
  await logInUser(page, firstSuperuser, firstSuperuserPassword)
  await expect(products).toBeVisible()
  await admin.click()
  await expect(page.getByRole("heading", { name: "用户与权限" })).toBeVisible()
  await logOutUser(page)

  // Stay in the same app instance to exercise account cache cleanup.
  await fillForm(page, email, password)
  await page.getByRole("button", { name: "登录" }).click()
  await expect(page).toHaveURL("/")
  await expect(page.getByTestId("user-menu")).toContainText(email)
  await expect(products).toBeVisible()
  await expect(admin).toHaveCount(0)

  await page.goto("/admin")
  await expect(page).toHaveURL("/")
  await expect(page.getByTestId("user-menu")).toContainText(email)
  await expect(admin).toHaveCount(0)
})

test("Log in with invalid password", async ({ page }) => {
  const password = randomPassword()

  await page.goto("/login")
  await fillForm(page, firstSuperuser, password)
  await page.getByRole("button", { name: "登录" }).click()

  await expect(page.getByText("邮箱或密码错误")).toBeVisible()
})

test("Successful log out", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "登录" }).click()

  await page.waitForURL("/")

  await expect(
    page.getByRole("heading", { name: "经营数据看板" }),
  ).toBeVisible()

  await page.getByTestId("user-menu").click()
  await page.getByRole("menuitem", { name: "退出登录" }).click()
  await page.waitForURL("/login")
})

test("Logged-out user cannot access protected routes", async ({ page }) => {
  await page.goto("/login")

  await fillForm(page, firstSuperuser, firstSuperuserPassword)
  await page.getByRole("button", { name: "登录" }).click()

  await page.waitForURL("/")

  await expect(
    page.getByRole("heading", { name: "经营数据看板" }),
  ).toBeVisible()

  await page.getByTestId("user-menu").click()
  await page.getByRole("menuitem", { name: "退出登录" }).click()
  await page.waitForURL("/login")

  await page.goto("/settings")
  await page.waitForURL("/login")
})

test("Redirects to /login when token is wrong", async ({ page }) => {
  await page.goto("/settings")
  await page.evaluate(() => {
    localStorage.setItem("access_token", "invalid_token")
  })
  await page.goto("/settings")
  await page.waitForURL("/login")
  await expect(page).toHaveURL("/login")
})
