import { expect, test } from "@playwright/test"
import { waitForEmailHtml } from "./utils/mailpit"
import { createUser } from "./utils/privateApi"
import { randomEmail, randomPassword } from "./utils/random"
import { logInUser } from "./utils/user"

test.use({ storageState: { cookies: [], origins: [] } })

function getResetLink(emailHtml: string) {
  const link = emailHtml.match(/\/reset-password#token=([^"]+)/)
  if (!link) throw new Error("Missing reset link with a token in the fragment")
  return { url: link[0], token: link[1] }
}

test("Password Recovery title is visible", async ({ page }) => {
  await page.goto("/recover-password")

  await expect(
    page.getByRole("heading", { name: "Password Recovery" }),
  ).toBeVisible()
})

test("Input is visible, empty and editable", async ({ page }) => {
  await page.goto("/recover-password")

  await expect(page.getByTestId("email-input")).toBeVisible()
  await expect(page.getByTestId("email-input")).toHaveText("")
  await expect(page.getByTestId("email-input")).toBeEditable()
})

test("Continue button is visible", async ({ page }) => {
  await page.goto("/recover-password")

  await expect(page.getByRole("button", { name: "Continue" })).toBeVisible()
})

test("User can reset password successfully using the link", async ({
  page,
  request,
}) => {
  const email = randomEmail()
  const newPassword = randomPassword()

  await createUser({ email, password: randomPassword() })

  await page.goto("/recover-password")
  await page.getByTestId("email-input").fill(email)

  await page.getByRole("button", { name: "Continue" }).click()

  const emailHtml = await waitForEmailHtml({
    request,
    query: `to:${email}`,
  })

  const { url, token } = getResetLink(emailHtml)
  const requestUrls: string[] = []
  page.on("request", (req) => requestUrls.push(req.url()))
  await page.goto(url)

  await page.getByTestId("new-password-input").fill(newPassword)
  await page.getByTestId("confirm-password-input").fill(newPassword)
  await page.getByRole("button", { name: "Reset Password" }).click()
  await expect(page.getByText("Password updated successfully")).toBeVisible()
  expect(requestUrls.some((requestUrl) => requestUrl.includes(token))).toBe(
    false,
  )

  // Check if the user is able to login with the new password
  await logInUser(page, email, newPassword)
})

test("Missing reset token redirects to login", async ({ page }) => {
  await page.goto("/reset-password")
  await expect(page).toHaveURL("/login")
})

test("Expired or invalid reset link", async ({ page }) => {
  const password = randomPassword()
  const invalidUrl = "/reset-password#token=invalidtoken"

  await page.goto(invalidUrl)

  await page.getByTestId("new-password-input").fill(password)
  await page.getByTestId("confirm-password-input").fill(password)
  await page.getByRole("button", { name: "Reset Password" }).click()

  await expect(page.getByText("Invalid token")).toBeVisible()
})

test("Weak new password validation", async ({ page, request }) => {
  const email = randomEmail()
  const weakPassword = "123"

  await createUser({ email, password: randomPassword() })

  await page.goto("/recover-password")
  await page.getByTestId("email-input").fill(email)
  await page.getByRole("button", { name: "Continue" }).click()

  const emailHtml = await waitForEmailHtml({
    request,
    query: `to:${email}`,
  })

  // Set a weak new password
  await page.goto(getResetLink(emailHtml).url)
  await page.getByTestId("new-password-input").fill(weakPassword)
  await page.getByTestId("confirm-password-input").fill(weakPassword)
  await page.getByRole("button", { name: "Reset Password" }).click()

  await expect(
    page.getByText("Password must be at least 8 characters"),
  ).toBeVisible()
})
