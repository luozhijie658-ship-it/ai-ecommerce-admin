import { useRef } from "react"

// Keep the key across a lost response. A changed request is a new operation.
export function useIdempotencyKey() {
  const last = useRef<{ payload: string; key: string } | null>(null)

  function keyFor(body: unknown) {
    const payload = JSON.stringify(body)
    if (!last.current || last.current.payload !== payload) {
      last.current = { payload, key: crypto.randomUUID() }
    }
    return last.current.key
  }

  return {
    keyFor,
    reset: () => {
      last.current = null
    },
  }
}
