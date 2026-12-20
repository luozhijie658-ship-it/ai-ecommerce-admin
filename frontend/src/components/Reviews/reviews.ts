import { queryOptions } from "@tanstack/react-query"
import { type ReviewPublic, ReviewsService } from "@/client"

// ProductPublic has a version, but only the review record contains the reason
// and the version of the product that the administrator actually reviewed.
export function latestRejectionQuery(productId: string) {
  return queryOptions({
    queryKey: ["reviews", "latestRejection", productId],
    queryFn: async ({ signal }): Promise<ReviewPublic | null> => {
      const { data } = await ReviewsService.readReviewHistory({
        path: { product_id: productId },
        query: { decision: "rejected", limit: 1 },
        signal,
      })
      return data.data[0] ?? null
    },
  })
}
