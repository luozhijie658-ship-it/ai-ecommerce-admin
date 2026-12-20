import { test as base, expect, type Locator, type Page } from "@playwright/test"
import { LoginService, UsersService } from "../../src/client"
import { firstSuperuser, firstSuperuserPassword } from "../config"
import { createUser } from "./privateApi"
import { randomEmail, randomPassword } from "./random"
import { logInUser } from "./user"

export const button = (scope: Page | Locator, name: string) =>
  scope.getByRole("button", { name, exact: true })

export async function approveProduct(page: Page, productId: string) {
  const url = `/reviews?productId=${productId}`
  if (!page.url().endsWith(url)) await page.goto(url)
  await button(page, "审核").click()
  const result = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith(`/products/${productId}/reviews/`),
  )
  await button(page.getByRole("dialog"), "审核通过").click()
  expect(await (await result).json()).toMatchObject({
    product_id: productId,
    status: "approved",
  })
  await expect(page.getByRole("dialog")).toBeHidden()
}

export const test = base.extend<{
  api: { baseURL: string | undefined; auth: string }
  operator: Page
}>({
  api: async ({ baseURL: frontendURL }, use) => {
    const baseURL = process.env.VITE_API_URL ?? frontendURL
    const { data } = await LoginService.loginAccessToken({
      baseURL,
      body: { username: firstSuperuser, password: firstSuperuserPassword },
    })
    await use({ baseURL, auth: data.access_token })
  },
  operator: async ({ api, browser, baseURL }, use) => {
    const email = randomEmail()
    const password = randomPassword()
    const operator = await browser.newPage({
      baseURL,
      storageState: { cookies: [], origins: [] },
    })
    const user = await createUser({ email, password })
    try {
      await logInUser(operator, email, password)
      await use(operator)
    } finally {
      await operator.close()
      await UsersService.deleteUser({ ...api, path: { user_id: user.id } })
    }
  },
})
