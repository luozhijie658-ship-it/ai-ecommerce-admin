import { isAxiosError } from "axios"

const errorMessages: Record<string, string> = {
  "Incorrect email or password": "邮箱或密码错误",
  "Inactive user": "账号已停用，请联系管理员",
  "Invalid token": "重置链接无效或已过期",
  "Incorrect password": "当前密码错误",
  "New password cannot be the same as the current one":
    "新密码不能与当前密码相同",
  "The user with this email already exists in the system.": "此邮箱已被使用",
  "User with this email already exists": "此邮箱已被使用",
  "User not found": "用户不存在",
  "The user with this id does not exist in the system": "用户不存在",
  "Administrators are not allowed to delete themselves":
    "管理员不能删除自己的账号",
  "Administrators may only manage other accounts": "只能管理其他成员的账号",
  "Administrator access has changed": "管理员权限已变更，请刷新页面",
  "Item not found": "条目不存在",
}

function extractErrorMessage(err: Error): string {
  if (isAxiosError<{ detail?: unknown }>(err)) {
    if (!err.response) return "无法连接服务器，请检查网络后重试"
    const { status, data } = err.response
    if (typeof data?.detail === "string") {
      const message = errorMessages[data.detail]
      if (typeof message === "string") return message
      if (/\p{Script=Han}/u.test(data.detail)) return data.detail
    }
    if (status === 401) return "登录已过期，请重新登录"
    if (status === 403) return "没有权限执行此操作"
    if (status === 422) return "提交的信息有误，请检查填写内容"
  }
  return "请求失败，请稍后重试"
}

export const handleError = function (this: (msg: string) => void, err: Error) {
  const errorMessage = extractErrorMessage(err)
  this(errorMessage)
}

export const getInitials = (name: string): string => {
  return name
    .split(" ")
    .slice(0, 2)
    .map((word) => word[0])
    .join("")
    .toUpperCase()
}
