import { expect, test } from "@playwright/test"

test.use({ storageState: { cookies: [], origins: [] } })

test("Login has no public registration entry", async ({ page }) => {
  await page.goto("/login")
  await expect(page.getByRole("button", { name: "Log In" })).toBeVisible()
  await expect(page.locator('a[href="/signup"]')).toHaveCount(0)
  await expect(page.getByText(/^sign up$/i)).toHaveCount(0)
})

test("The old signup URL has no registration form", async ({ page }) => {
  await page.goto("/signup")
  await expect(
    page
      .getByTestId("not-found")
      .or(page.getByRole("button", { name: "Log In" })),
  ).toBeVisible()
  await expect(page.getByTestId("confirm-password-input")).toHaveCount(0)
  await expect(page.getByRole("button", { name: "Sign Up" })).toHaveCount(0)
})
