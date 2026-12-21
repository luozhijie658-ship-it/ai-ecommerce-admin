import { expect, test } from "@playwright/test"
import { firstSuperuser, firstSuperuserPassword } from "./config.ts"
import { createUser } from "./utils/privateApi"
import { randomEmail, randomPassword } from "./utils/random"
import { logInUser } from "./utils/user"

test("Admin page is accessible and shows correct title", async ({ page }) => {
  await page.goto("/admin")
  await expect(page.getByRole("heading", { name: "用户与权限" })).toBeVisible()
  await expect(page.getByText("管理团队成员的账号与权限")).toBeVisible()
})

test("Add User button is visible", async ({ page }) => {
  await page.goto("/admin")
  await expect(page.getByRole("button", { name: "添加用户" })).toBeVisible()
})

test("Administrators cannot manage their own account from the table", async ({
  page,
}) => {
  // Keep the signed-in administrator on page one regardless of fixture count.
  await page.route(
    (url) => url.pathname.endsWith("/users/"),
    async (route) => {
      const response = await route.fetch({
        url: new URL("me", route.request().url()).href,
      })
      await route.fulfill({
        response,
        json: { data: [await response.json()], count: 1 },
      })
    },
  )
  await page.goto("/admin")
  const ownRow = page.getByRole("row").filter({ hasText: firstSuperuser })
  await expect(ownRow.getByText("当前用户")).toBeVisible()
  await expect(ownRow.getByRole("button")).toHaveCount(0)
})

test.describe("Admin user management", () => {
  test("Create a new user successfully", async ({ page }) => {
    await page.goto("/admin")

    const email = randomEmail()
    const password = randomPassword()
    const fullName = "Test User Admin"

    await page.getByRole("button", { name: "添加用户" }).click()

    await expect(page.getByRole("combobox", { name: "角色" })).toHaveText(
      "运营",
    )
    await page.getByLabel("邮箱").fill(email)
    await page.getByLabel("姓名").fill(fullName)
    await page.getByLabel("设置密码").fill(password)
    await page.getByLabel("确认密码").fill(password)

    await page.getByRole("button", { name: "保存" }).click()

    await expect(page.getByText("用户已创建")).toBeVisible()

    await expect(page.getByRole("dialog")).not.toBeVisible()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await expect(userRow.getByText("运营")).toBeVisible()
  })

  test("Create an administrator", async ({ page }) => {
    await page.goto("/admin")

    const email = randomEmail()
    const password = randomPassword()

    await page.getByRole("button", { name: "添加用户" }).click()

    await page.getByLabel("邮箱").fill(email)
    await page.getByLabel("设置密码").fill(password)
    await page.getByLabel("确认密码").fill(password)
    await page.getByRole("combobox", { name: "角色" }).click()
    await page.getByRole("option", { name: "管理员" }).click()
    await page.getByLabel("启用账号").check()

    await page.getByRole("button", { name: "保存" }).click()

    await expect(page.getByText("用户已创建")).toBeVisible()

    await expect(page.getByRole("dialog")).not.toBeVisible()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await expect(userRow.getByText("管理员")).toBeVisible()
  })

  test("Edit a user successfully", async ({ page }) => {
    await page.goto("/admin")

    const email = randomEmail()
    const password = randomPassword()
    const originalName = "Original Name"
    const updatedName = "Updated Name"

    await page.getByRole("button", { name: "添加用户" }).click()
    await page.getByLabel("邮箱").fill(email)
    await page.getByLabel("姓名").fill(originalName)
    await page.getByLabel("设置密码").fill(password)
    await page.getByLabel("确认密码").fill(password)
    await page.getByRole("button", { name: "保存" }).click()

    await expect(page.getByText("用户已创建")).toBeVisible()
    await expect(page.getByRole("dialog")).not.toBeVisible()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await userRow.getByRole("button").click()

    await page.getByRole("menuitem", { name: "编辑用户" }).click()

    await page.getByLabel("姓名").fill(updatedName)
    await page.getByRole("combobox", { name: "角色" }).click()
    await page.getByRole("option", { name: "管理员" }).click()
    await page.getByLabel("启用账号").uncheck()
    await page.getByRole("button", { name: "保存" }).click()

    await expect(page.getByText("用户信息已更新")).toBeVisible()
    await expect(userRow.getByText(updatedName)).toBeVisible()
    await expect(userRow.getByText("管理员")).toBeVisible()
    await expect(userRow.getByText("已停用")).toBeVisible()
  })

  test("Delete a user successfully", async ({ page }) => {
    await page.goto("/admin")

    const email = randomEmail()
    const password = randomPassword()

    await page.getByRole("button", { name: "添加用户" }).click()
    await page.getByLabel("邮箱").fill(email)
    await page.getByLabel("设置密码").fill(password)
    await page.getByLabel("确认密码").fill(password)
    await page.getByRole("button", { name: "保存" }).click()

    await expect(page.getByText("用户已创建")).toBeVisible()

    await expect(page.getByRole("dialog")).not.toBeVisible()

    const userRow = page.getByRole("row").filter({ hasText: email })
    await userRow.getByRole("button").click()

    await page.getByRole("menuitem", { name: "删除用户" }).click()

    await page.getByRole("button", { name: "删除" }).click()

    await expect(page.getByText("用户已删除")).toBeVisible()

    await expect(
      page.getByRole("row").filter({ hasText: email }),
    ).not.toBeVisible()
  })

  test("Cancel user creation", async ({ page }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "添加用户" }).click()
    await page.getByLabel("邮箱").fill("test@example.com")

    await page.getByRole("button", { name: "取消" }).click()

    await expect(page.getByRole("dialog")).not.toBeVisible()
  })

  test("Email is required and must be valid", async ({ page }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "添加用户" }).click()

    await page.getByLabel("邮箱").fill("invalid-email")
    await page.getByLabel("邮箱").blur()

    await expect(page.getByText("请输入有效的邮箱地址")).toBeVisible()
  })

  test("Password must be at least 8 characters", async ({ page }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "添加用户" }).click()

    await page.getByLabel("邮箱").fill(randomEmail())
    await page.getByLabel("设置密码").fill("short")
    await page.getByLabel("确认密码").fill("short")
    await page.getByRole("button", { name: "保存" }).click()

    await expect(page.getByText("密码至少需要 8 个字符")).toBeVisible()
  })

  test("Passwords must match", async ({ page }) => {
    await page.goto("/admin")

    await page.getByRole("button", { name: "添加用户" }).click()

    await page.getByLabel("邮箱").fill(randomEmail())
    await page.getByLabel("设置密码").fill(randomPassword())
    await page.getByLabel("确认密码").fill("different12345")
    await page.getByLabel("确认密码").blur()

    await expect(page.getByText("两次输入的密码不一致")).toBeVisible()
  })
})

test.describe("Admin page access control", () => {
  test.use({ storageState: { cookies: [], origins: [] } })

  test("Operator cannot access admin page", async ({ page }) => {
    const email = randomEmail()
    const password = randomPassword()

    await createUser({ email, password })
    await logInUser(page, email, password)

    await page.goto("/admin")

    await expect(
      page.getByRole("heading", { name: "用户与权限" }),
    ).not.toBeVisible()
    await expect(page).toHaveURL("/")
  })

  test("Administrator can access admin page", async ({ page }) => {
    await logInUser(page, firstSuperuser, firstSuperuserPassword)

    await page.goto("/admin")

    await expect(
      page.getByRole("heading", { name: "用户与权限" }),
    ).toBeVisible()
  })
})
