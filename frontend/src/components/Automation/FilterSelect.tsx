import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select"

interface FilterSelectProps<T extends string> {
  label: string
  value: T | undefined
  options: Record<T, string>
  onChange: (value: T | undefined) => void
  all: string
  className?: string
}

export function FilterSelect<T extends string>({
  label,
  value,
  options,
  onChange,
  all,
  className,
}: FilterSelectProps<T>) {
  return (
    <Select
      value={value ?? "all"}
      onValueChange={(key) => onChange(key === "all" ? undefined : (key as T))}
    >
      <SelectTrigger aria-label={label} className={className}>
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        <SelectItem value="all">{all}</SelectItem>
        {(Object.keys(options) as T[]).map((key) => (
          <SelectItem key={key} value={key}>
            {options[key]}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
