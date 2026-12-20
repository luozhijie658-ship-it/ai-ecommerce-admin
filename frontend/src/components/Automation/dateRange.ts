// List endpoints use [from, to). Include the entire local end day, even across DST.
function dayStart(day?: string, nextDay = false) {
  if (day?.length !== 10) return undefined
  const date = new Date(`${day}T00:00:00`)
  if (nextDay) date.setDate(date.getDate() + 1)
  const iso = date.toJSON()
  return iso?.length === 24 && !iso.startsWith("0000") ? iso : undefined
}

export function dateRange(start?: string, end?: string) {
  const from = dayStart(start)
  const to = dayStart(end, true)
  const invalid = !!(
    (start && !from) ||
    (end && !to) ||
    (start && end && start > end)
  )
  return { from, to, invalid }
}
