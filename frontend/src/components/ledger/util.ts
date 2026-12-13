/**
 * 台账页的纯函数（模型中心 0.36.0）—— 抽出来是为了能在没有组件挂载库的前提下单测。
 */

/** 列名 snake_case → 出参 / 入参的 camelCase（`file_size_mb` → `fileSizeMb`） */
export function toCamel(key: string): string {
  return key.replace(/_([a-z0-9])/g, (_, c: string) => c.toUpperCase())
}

/**
 * camelCase → 列名 snake_case（`fileSizeMb` → `file_size_mb`）。
 *
 * 只在「小写/数字 → 大写」的边界插下划线：数字本身不拆，
 * 否则 `checksumSha256` 会变成 `checksum_sha_2_5_6`、对不上后端列名。
 */
export function toSnake(key: string): string {
  return key.replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase()
}

/** 状态码 → `el-tag` 的类型（只管颜色语义，文案一律走 i18n / 后端标签） */
export function statusTag(status: string): 'success' | 'warning' | 'info' | 'danger' {
  if (['void', 'rejected', 'disabled', 'shortage', 'failed'].includes(status)) return 'danger'
  if (
    [
      'done',
      'confirmed',
      'released',
      'accepted',
      'ready',
      'approved',
      'effective',
      // EHS（0.38.0）：已处置 / 已销毁 / 台账正常 / 发运已签收
      'disposed',
      'destroyed',
      'normal',
      'signed',
    ].includes(status)
  ) {
    return 'success'
  }
  if (
    [
      'frozen',
      'paused',
      'recheck',
      'approving',
      'in_progress',
      'comparing',
      'processing',
      'queued',
      'printing',
      'post_process',
      'spraying',
      'baking',
      'verified',
      'in_use',
      // EHS / 交付 / 集成（0.38.0）：待确认、待发运、已发运、已产生、已入暂存间、执行中
      'pending',
      'shipped',
      'recorded',
      'stored',
      'running',
    ].includes(status)
  ) {
    return 'warning'
  }
  return 'info'
}
