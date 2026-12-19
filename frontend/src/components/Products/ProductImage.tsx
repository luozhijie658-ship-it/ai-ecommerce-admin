import { cn } from "@/lib/utils"

const placeholder = "/images/product-placeholder.webp"

interface ProductImageProps {
  src?: string | null
  alt: string
  className?: string
  onUnavailable?: () => void
}

export function ProductImage({
  src,
  alt,
  className,
  onUnavailable,
}: ProductImageProps) {
  return (
    <img
      src={src || placeholder}
      alt={alt}
      className={cn("shrink-0 rounded-md bg-muted object-cover", className)}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={({ currentTarget }) => {
        if (currentTarget.getAttribute("src") !== placeholder) {
          currentTarget.src = placeholder
          onUnavailable?.()
        }
      }}
    />
  )
}
