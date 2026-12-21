import { BRAND_NAME } from "@/lib/brand"

export function Footer() {
  return (
    <footer className="py-5 text-center text-xs text-muted-foreground">
      © {new Date().getFullYear()} {BRAND_NAME}
    </footer>
  )
}
