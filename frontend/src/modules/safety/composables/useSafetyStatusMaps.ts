/**
 * 安全巡检域（B8）的状态 / 等级 → 标签色与文案映射。
 *
 * **零依赖**：不 import Vue、不 import 组件、不 import vue-i18n —— 只导出纯函数与常量表，
 * 便于单测直接断言。文案函数通过参数接收翻译函数（调用方传 `useI18n().t`），
 * 未知取值一律回落成原始值（与重构前 `return key` 的口径一致）。
 */

export type SafetyTagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

/** 翻译函数（由调用方传 `useI18n().t`） */
export type TranslateFn = (key: string) => string

/* ---------------- 标签色 ---------------- */

const PLAN_STATUS_TAG: Record<string, SafetyTagType> = {
  active: 'success',
  paused: 'warning',
  finished: 'info',
}
const RESULT_TAG: Record<string, SafetyTagType> = { normal: 'success', abnormal: 'danger' }
const LEVEL_TAG: Record<string, SafetyTagType> = {
  low: 'info',
  medium: 'warning',
  high: 'danger',
  critical: 'danger',
}
const HAZARD_STATUS_TAG: Record<string, SafetyTagType> = {
  open: 'danger',
  rectifying: 'warning',
  verified: 'primary',
  closed: 'success',
}
const INSPECTION_STATUS_TAG: Record<string, SafetyTagType> = {
  draft: 'info',
  submitted: 'primary',
  closed: 'success',
}

/* ---------------- 巡检计划状态 ---------------- */

export function planStatusTag(v: unknown): SafetyTagType {
  return PLAN_STATUS_TAG[String(v)] ?? 'info'
}

export function planStatusLabel(v: unknown, t: TranslateFn): string {
  const key = String(v)
  if (key === 'active') return t('safety.plan.statusActive')
  if (key === 'paused') return t('safety.plan.statusPaused')
  if (key === 'finished') return t('safety.plan.statusFinished')
  return key
}

/* ---------------- 巡检结果 ---------------- */

export function resultTag(v: unknown): SafetyTagType {
  return RESULT_TAG[String(v)] ?? 'info'
}

export function resultLabel(v: unknown, t: TranslateFn): string {
  return String(v) === 'abnormal'
    ? t('safety.inspection.resultAbnormal')
    : t('safety.inspection.resultNormal')
}

/* ---------------- 巡检记录状态 ---------------- */

export function inspectionStatusTag(v: unknown): SafetyTagType {
  return INSPECTION_STATUS_TAG[String(v)] ?? 'info'
}

export function inspectionStatusLabel(v: unknown, t: TranslateFn): string {
  const key = String(v)
  if (key === 'draft') return t('safety.inspection.statusDraft')
  if (key === 'submitted') return t('safety.inspection.statusSubmitted')
  if (key === 'closed') return t('safety.inspection.statusClosed')
  return key
}

/* ---------------- 隐患等级 ---------------- */

export function levelTag(v: unknown): SafetyTagType {
  return LEVEL_TAG[String(v)] ?? 'info'
}

export function levelLabel(v: unknown, t: TranslateFn): string {
  const key = String(v)
  if (key === 'low') return t('safety.hazard.levelLow')
  if (key === 'medium') return t('safety.hazard.levelMedium')
  if (key === 'high') return t('safety.hazard.levelHigh')
  if (key === 'critical') return t('safety.hazard.levelCritical')
  return key
}

/* ---------------- 隐患状态 ---------------- */

export function hazardStatusTag(v: unknown): SafetyTagType {
  return HAZARD_STATUS_TAG[String(v)] ?? 'info'
}

export function hazardStatusLabel(v: unknown, t: TranslateFn): string {
  const key = String(v)
  if (key === 'open') return t('safety.hazard.statusOpen')
  if (key === 'rectifying') return t('safety.hazard.statusRectifying')
  if (key === 'verified') return t('safety.hazard.statusVerified')
  if (key === 'closed') return t('safety.hazard.statusClosed')
  return key
}
