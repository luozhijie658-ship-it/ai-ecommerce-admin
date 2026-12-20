import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { Sparkles } from "lucide-react"
import { useEffect, useId, useRef, useState } from "react"
import { useForm, useFormContext } from "react-hook-form"
import { toast } from "sonner"
import { z } from "zod"

import { type ProductPublic, ProductsService } from "@/client"
import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { LoadingButton } from "@/components/ui/loading-button"
import { ProductImage } from "./ProductImage"
import { RejectionReason } from "./ProductTable"
import {
  imageGenerationError,
  productError,
  productQuery,
  refreshProductLists,
} from "./products"

const price = z
  .string()
  .trim()
  .regex(/^\d{1,10}(\.\d{1,2})?$/, "请输入非负金额，最多 10 位整数、2 位小数")

const imageUrl = z
  .string()
  .trim()
  .max(2048, "主图地址最多 2048 个字符")
  .refine(
    (url) =>
      !url ||
      (/^https?:\/\/[^/?#\\]/i.test(url) &&
        !/\s/.test(url) &&
        URL.canParse(url)),
    "请输入完整的 HTTP 或 HTTPS 图片地址",
  )

const schema = z.object({
  name: z
    .string()
    .trim()
    .min(1, "请输入商品名称")
    .max(255, "名称最多 255 个字符"),
  category: z
    .string()
    .trim()
    .min(1, "请输入类目")
    .max(100, "类目最多 100 个字符"),
  source_platform: z
    .string()
    .trim()
    .min(1, "请输入来源平台")
    .max(100, "来源平台最多 100 个字符"),
  cost_price: price,
  sale_price: price,
  image_url: imageUrl,
})

type ProductFields = z.infer<typeof schema>

function ProductField({
  name,
  label,
  placeholder,
  readOnly,
}: {
  name: Exclude<keyof ProductFields, "image_url">
  label: string
  placeholder: string
  readOnly?: boolean
}) {
  const { control } = useFormContext<ProductFields>()
  const isPrice = name === "cost_price" || name === "sale_price"
  return (
    <FormField
      control={control}
      name={name}
      render={({ field }) => (
        <FormItem>
          <FormLabel>{label}</FormLabel>
          <FormControl>
            <Input
              {...field}
              required
              readOnly={readOnly}
              inputMode={isPrice ? "decimal" : "text"}
              placeholder={placeholder}
            />
          </FormControl>
          <FormMessage />
        </FormItem>
      )}
    />
  )
}

function ImagePreview({ value }: { value: string }) {
  const [src, setSrc] = useState(() => imageUrl.safeParse(value).data)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    // Avoid requesting each partial URL as it is typed.
    const timer = setTimeout(() => {
      const url = imageUrl.safeParse(value).data
      if (url !== src) {
        setFailed(false)
        setSrc(url)
      }
    }, 300)
    return () => clearTimeout(timer)
  }, [value, src])
  return (
    <div className="w-20 sm:row-span-3 sm:w-40">
      <ProductImage
        key={src}
        src={src}
        alt="商品主图预览"
        className="aspect-square w-full rounded-lg border"
        onUnavailable={() => setFailed(true)}
      />
      {failed && (
        <p role="status" className="mt-1 text-xs text-destructive">
          图片加载失败
        </p>
      )}
    </div>
  )
}

interface ProductFormProps {
  product?: ProductPublic
  onClose: () => void
  onSaved: (product: ProductPublic) => void
}

export function ProductForm({ product, onClose, onSaved }: ProductFormProps) {
  const queryClient = useQueryClient()
  const form = useForm<ProductFields>({
    resolver: zodResolver(schema),
    mode: "onBlur",
    defaultValues: {
      name: product?.name ?? "",
      category: product?.category ?? "",
      source_platform: product?.source_platform ?? "",
      cost_price: product?.cost_price ?? "",
      sale_price: product?.sale_price ?? "",
      image_url: product?.image_url ?? "",
    },
  })
  const { dirtyFields, isDirty } = form.formState
  const descriptionId = useId()
  const [description, setDescription] = useState("")
  const imageRequest = useRef<AbortController | null>(null)
  useEffect(() => () => imageRequest.current?.abort(), [])

  function setImage(url: string) {
    form.setValue("image_url", url, { shouldDirty: true, shouldValidate: true })
  }

  const generate = useMutation({
    mutationFn: async (signal: AbortSignal) => {
      const { name, category } = form.getValues()
      const { data } = await ProductsService.generateProductImage({
        signal,
        body: {
          name: name.trim(),
          category: category.trim(),
          description: description.trim() || undefined,
        },
      })
      return data.image_url
    },
    onSuccess: setImage,
    onSettled: () => {
      imageRequest.current = null
    },
  })

  async function generateImage() {
    const valid = await form.trigger(["name", "category"], {
      shouldFocus: true,
    })
    if (!valid || imageRequest.current) return
    imageRequest.current = new AbortController()
    generate.mutate(imageRequest.current.signal)
  }

  const save = useMutation({
    mutationFn: async (values: ProductFields): Promise<ProductPublic> => {
      const body = { ...values, image_url: values.image_url || null }
      if (!product) return (await ProductsService.createProduct({ body })).data
      const changes = Object.entries(body).filter(([key]) => key in dirtyFields)
      const { data } = await ProductsService.updateProduct({
        path: { id: product.id },
        body: Object.fromEntries(changes),
      })
      return data
    },
    onSuccess: (saved) => {
      if (product?.status === "rejected" && saved.version === product.version) {
        form.setError("root", {
          message: "商品资料没有实际变化，请根据驳回原因修改。",
        })
        return
      }
      onSaved(saved)
    },
    onError: (error) => {
      const status = isAxiosError(error) && error.response?.status
      if (status === 404 || status === 409) {
        toast.error(productError(error))
        refreshProductLists(queryClient)
        if (product && status === 409)
          queryClient.prefetchQuery(productQuery(product.id))
        onClose()
      }
    },
  })
  const canSave = !generate.isPending && (!product || isDirty)
  const needsReview =
    product?.status === "approved" || product?.status === "delisted"

  return (
    <Dialog open onOpenChange={(open) => !open && !save.isPending && onClose()}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-xl">
        <DialogHeader className="text-left">
          <DialogTitle>{product ? "编辑商品" : "新增商品"}</DialogTitle>
          <DialogDescription>
            {product?.status === "rejected"
              ? "暂存后仍为已驳回。请根据驳回原因修改资料，再到商品库提交重审。"
              : needsReview
                ? "修改商品资料后，需重新审核通过才能上架。"
                : "审核通过后即可上架。主图和补充描述选填，其他字段必填。"}
          </DialogDescription>
          {product?.status === "rejected" && (
            <RejectionReason productId={product.id} />
          )}
        </DialogHeader>
        <Form {...form}>
          <form
            noValidate
            onSubmit={form.handleSubmit((values) => {
              if (canSave && !save.isPending) save.mutate(values)
            })}
          >
            <fieldset className="grid min-w-0 gap-5" disabled={save.isPending}>
              <ProductField
                name="name"
                label="商品名称"
                placeholder="请输入商品名称"
                readOnly={generate.isPending}
              />
              <div className="grid grid-cols-2 items-start gap-4">
                <ProductField
                  name="category"
                  label="类目"
                  placeholder="如 杯具"
                  readOnly={generate.isPending}
                />
                <ProductField
                  name="source_platform"
                  label="来源平台"
                  placeholder="如 1688"
                />
                <ProductField
                  name="cost_price"
                  label="成本价"
                  placeholder="0.00"
                />
                <ProductField
                  name="sale_price"
                  label="售价"
                  placeholder="0.00"
                />
              </div>
              <FormField
                control={form.control}
                name="image_url"
                render={({ field }) => (
                  <div className="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-3 rounded-xl bg-muted/50 p-3">
                    <ImagePreview value={field.value} />
                    <FormItem>
                      <FormLabel>主图 URL（选填）</FormLabel>
                      <FormControl>
                        <Input
                          {...field}
                          className="bg-background"
                          type="url"
                          readOnly={generate.isPending}
                          placeholder="https://example.com/image.jpg"
                        />
                      </FormControl>
                      <FormMessage />
                    </FormItem>
                    <div className="col-span-2 grid gap-2 sm:col-span-1">
                      <Label htmlFor={descriptionId}>补充描述（选填）</Label>
                      <Input
                        id={descriptionId}
                        className="bg-background"
                        value={description}
                        maxLength={1000}
                        readOnly={generate.isPending}
                        placeholder="仅用于生图，如白釉、木柄、浅灰背景"
                        onChange={(event) => setDescription(event.target.value)}
                      />
                    </div>
                    <div className="col-span-2 flex flex-wrap items-center justify-between gap-1 sm:col-span-1">
                      <LoadingButton
                        type="button"
                        variant="outline"
                        size="sm"
                        loading={generate.isPending}
                        aria-live="polite"
                        onClick={generateImage}
                      >
                        {generate.isPending ? (
                          "生成中…"
                        ) : (
                          <>
                            <Sparkles /> AI 生成商品图
                          </>
                        )}
                      </LoadingButton>
                      {field.value && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          disabled={generate.isPending}
                          onClick={() => setImage("")}
                        >
                          清空
                        </Button>
                      )}
                    </div>
                    {generate.isError && (
                      <p
                        role="alert"
                        className="col-span-2 text-sm text-destructive"
                      >
                        {imageGenerationError(generate.error)}
                      </p>
                    )}
                  </div>
                )}
              />
              {form.formState.errors.root && (
                <p role="alert" className="text-sm text-destructive">
                  {form.formState.errors.root.message}
                </p>
              )}
              {save.isError && (
                <p role="alert" className="text-sm text-destructive">
                  {productError(save.error)}
                </p>
              )}
              <DialogFooter>
                <Button type="button" variant="outline" onClick={onClose}>
                  取消
                </Button>
                <LoadingButton
                  type="submit"
                  disabled={!canSave}
                  loading={save.isPending}
                >
                  {product?.status === "rejected" ? "暂存修改" : "保存"}
                </LoadingButton>
              </DialogFooter>
            </fieldset>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  )
}
