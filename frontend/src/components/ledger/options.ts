import { useI18n } from 'vue-i18n'

/**
 * 台账检索下拉的选项（模型中心 0.36.0）。
 *
 * 枚举码清单直接取自 `<ns>.option.<列名>`（由后端字段规格生成、两侧 locale 同步维护），
 * 标签走 `t()` —— 页面不手抄枚举码，后端加值后前端自动跟上。
 *
 * `tm()` 取不到（键缺失 / 形状不对）时返回空数组：检索下拉退化成「只有关键词」，
 * 不会因为一个可选筛选项把整个列表页搞崩。
 */
export function useLedgerOptions(ns: string) {
  const { t, te, tm } = useI18n()

  function opts(col: string): { label: string; value: string }[] {
    const raw = tm(`${ns}.option.${col}`) as unknown
    if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return []
    return Object.keys(raw as Record<string, unknown>).map((code) => {
      const key = `${ns}.option.${col}.${code}`
      return { label: te(key) ? t(key) : code, value: code }
    })
  }

  /** 枚举码 → 译文（键缺失时回落成码本身，空值回落成 `-`） */
  function label(col: string, code: unknown): string {
    const c = typeof code === 'string' ? code : String(code ?? '')
    if (!c) return '-'
    const key = `${ns}.option.${col}.${c}`
    return te(key) ? t(key) : c
  }

  /**
   * 造一个 `ListColumn.formatter` —— 表格里的枚举列渲染成译文而不是裸英文码。
   *
   * `prop` 传 camelCase（出参形态），内部按列名找 i18n 键。
   */
  function fmt(prop: string): (row: Record<string, unknown>) => string {
    const col = prop.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase()
    return (row) => label(col, row[prop])
  }

  return { opts, label, fmt }
}
