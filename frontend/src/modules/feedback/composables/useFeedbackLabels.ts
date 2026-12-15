/**
 * 反馈 BBS 的枚举 → 文案 / 标签色。
 *
 * 后端也下发 `statusText` / `categoryText`（中文），但界面文案一律走 i18n
 * （`scan:literal:strict` 会拦硬编码中文，且英文模式下必须能切换），所以这里按枚举值取键，
 * 后端文案只作为「键缺失」时的兜底。
 */

import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import type { FeedbackCategory, FeedbackReplyKind, FeedbackSeverity, FeedbackStatus } from '@/api/feedback'

export const CATEGORIES: FeedbackCategory[] = ['bug', 'suggestion', 'feature', 'other']
export const SEVERITIES: FeedbackSeverity[] = ['p0', 'p1', 'p2', 'p3']
export const STATUSES: FeedbackStatus[] = ['open', 'in_progress', 'resolved', 'closed', 'rejected', 'duplicate']
/** 全部回复类型；`comment` 提交人也能用，其余仅开发者 */
export const REPLY_KINDS: FeedbackReplyKind[] = [
  'comment',
  'fix',
  'plan',
  'release',
  'needmore',
  'wontfix',
  'duplicate',
  'internal',
  'verify',
  'reopen',
]
export const DEVELOPER_KINDS: FeedbackReplyKind[] = REPLY_KINDS.filter((k) => k !== 'comment')

type TagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

const STATUS_TAG: Record<FeedbackStatus, TagType> = {
  open: 'warning',
  in_progress: 'primary',
  resolved: 'success',
  closed: 'info',
  rejected: 'info',
  duplicate: 'info',
}

const SEVERITY_TAG: Record<FeedbackSeverity, TagType> = {
  p0: 'danger',
  p1: 'warning',
  p2: 'primary',
  p3: 'info',
}

const CATEGORY_TAG: Record<FeedbackCategory, TagType> = {
  bug: 'danger',
  suggestion: 'success',
  feature: 'primary',
  other: 'info',
}

const REPLY_KIND_KEY: Record<FeedbackReplyKind, string> = {
  comment: 'kindComment',
  fix: 'kindFix',
  plan: 'kindPlan',
  release: 'kindRelease',
  needmore: 'kindNeedmore',
  wontfix: 'kindWontfix',
  duplicate: 'kindDuplicate',
  internal: 'kindInternal',
  verify: 'kindVerify',
  reopen: 'kindReopen',
}

const REPLY_KIND_TAG: Record<FeedbackReplyKind, TagType> = {
  comment: 'info',
  fix: 'success',
  plan: 'primary',
  release: 'success',
  needmore: 'warning',
  wontfix: 'info',
  duplicate: 'info',
  internal: 'warning',
  verify: 'success',
  reopen: 'warning',
}

export function useFeedbackLabels() {
  const { t } = useI18n()

  const categoryOptions = computed(() => CATEGORIES.map((v) => ({ value: v, label: t(`feedback.category.${v}`) })))
  const severityOptions = computed(() => [
    { value: '', label: t('feedback.severity.unset') },
    ...SEVERITIES.map((v) => ({ value: v, label: t(`feedback.severity.${v}`) })),
  ])
  const statusOptions = computed(() => STATUSES.map((v) => ({ value: v, label: t(`feedback.status.${v}`) })))
  const replyKindOptions = computed(() =>
    REPLY_KINDS.map((v) => ({ value: v, label: t(`feedback.reply.${REPLY_KIND_KEY[v]}`) })),
  )

  function categoryLabel(v: string): string {
    return CATEGORIES.includes(v as FeedbackCategory) ? t(`feedback.category.${v}`) : v
  }
  function severityLabel(v: string): string {
    return SEVERITIES.includes(v as FeedbackSeverity) ? t(`feedback.severity.${v}`) : t('feedback.severity.unset')
  }
  function statusLabel(v: string): string {
    return STATUSES.includes(v as FeedbackStatus) ? t(`feedback.status.${v}`) : v
  }
  function replyKindLabel(v: string): string {
    return v in REPLY_KIND_KEY ? t(`feedback.reply.${REPLY_KIND_KEY[v as FeedbackReplyKind]}`) : v
  }

  return {
    categoryOptions,
    severityOptions,
    statusOptions,
    replyKindOptions,
    categoryLabel,
    severityLabel,
    statusLabel,
    replyKindLabel,
    categoryTagType: (v: string): TagType => CATEGORY_TAG[v as FeedbackCategory] ?? 'info',
    severityTagType: (v: string): TagType => SEVERITY_TAG[v as FeedbackSeverity] ?? 'info',
    statusTagType: (v: string): TagType => STATUS_TAG[v as FeedbackStatus] ?? 'info',
    replyKindTagType: (v: string): TagType => REPLY_KIND_TAG[v as FeedbackReplyKind] ?? 'info',
  }
}
