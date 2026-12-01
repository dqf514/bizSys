export function formatMoney(
  value: number | string | null | undefined,
  currency = 'CNY',
  locale = 'zh-CN',
): string {
  const amount = Number(value)
  if (value === null || value === undefined || value === '' || !Number.isFinite(amount)) return '-'
  return `${currency} ${amount.toLocaleString(locale, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}
