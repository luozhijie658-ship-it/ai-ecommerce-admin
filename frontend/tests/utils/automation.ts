import { test as base, type Locator, type Page } from "@playwright/test"
import { LoginService, UsersService } from "../../src/client"
import { firstSuperuser, firstSuperuserPassword } from "../config"
import { createUser } from "./privateApi"
import { randomEmail, randomPassword } from "./random"
import { logInUser } from "./user"

export const button = (scope: Page | Locator, name: string) =>
  scope.getByRole("button", { name, exact: true })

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
