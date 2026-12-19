import { useFormContext } from "react-hook-form"
import { z } from "zod"

import type { UserRole } from "@/client"
import {
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

export const roleSchema = z.enum(["operator", "admin"])
export const roleLabels: Record<UserRole, string> = {
  operator: "运营",
  admin: "管理员",
}

export function UserRoleField() {
  const { control } = useFormContext<{ role: UserRole }>()

  return (
    <FormField
      control={control}
      name="role"
      render={({ field }) => (
        <FormItem>
          <FormLabel>Role</FormLabel>
          <Select value={field.value} onValueChange={field.onChange}>
            <FormControl>
              <SelectTrigger
                className="w-full"
                ref={field.ref}
                onBlur={field.onBlur}
              >
                <SelectValue />
              </SelectTrigger>
            </FormControl>
            <SelectContent>
              {roleSchema.options.map((role) => (
                <SelectItem key={role} value={role}>
                  {roleLabels[role]}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <FormMessage />
        </FormItem>
      )}
    />
  )
}
