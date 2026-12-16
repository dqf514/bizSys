<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  status: string
  /** i18n prefix, e.g. `contract.contract.status` or `common.status` */
  i18nPrefix?: string
}>()

const { t } = useI18n()

const typeMap: Record<string, string> = {
  enabled: 'success',
  disabled: 'info',
  draft: 'info',
  approving: 'warning',
  approved: 'success',
  rejected: 'danger',
  voided: 'info',
  pending: 'warning',
  issued: 'success',
  invoicing: 'warning',
  invoiced: 'success',
  paid: 'success',
  settled: 'success',
  confirmed: 'success',
  failed: 'danger',
  active: 'success',
  suspended: 'warning',
  expired: 'info',
  revoked: 'danger',
  objected: 'danger',
  done: 'success',
  in_progress: 'primary',
  finished: 'success',
  stopped: 'danger',
  in: 'success',
  out: 'warning',
  running: '',
  withdrawn: 'info',
  uploaded: '',
  sealed: 'success',
  published: 'primary',
  evaluating: 'warning',
  awarding: 'warning',
  awarded: 'success',
  terminated: 'danger',
  visiting: 'primary',
  left: 'success',
  overdue: 'danger',
  cancelled: 'info',
}

const type = computed(() => (typeMap[String(props.status ?? '')] ?? 'info') as '' | 'success' | 'warning' | 'info' | 'danger')

const label = computed(() => {
  // FB202612150011 #11⑥：status 可能为 undefined（行字段缺失）——直接 .split 会抛
  // 「Cannot read properties of undefined (reading 'split')」，渲染期持续报错。统一兜底。
  const s = String(props.status ?? '')
  if (!s) return '-'
  const prefix = props.i18nPrefix ?? 'common.status'
  const key = `${prefix}.${s}`
  const translated = t(key)
  if (translated !== key) return translated
  // 兼容 statusXxx 扁平键（contract/task/approval 等命名空间用的是这种写法）
  const camelKey = `${prefix}${s
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join('')}`
  const camel = t(camelKey)
  return camel === camelKey ? s : camel
})
</script>

<template>
  <el-tag :type="type || 'info'" class="status-tag" size="small" effect="light" round>{{ label }}</el-tag>
</template>

<style>
/* FB202612150007 #7③：深色模式下 light 徽标文字极暗几乎不可见 ——
   显式用**深色语义令牌**（亮文字 + 同色半透明底/边），不再依赖 EP 主题变量继承
   （应用的 element-vars.css 对 primary-light-* 的深色覆盖会破坏 EP 徽标配色）。
   只作用于 .status-tag，不影响页面里其它 el-tag。 */
html[data-theme='dark'] .status-tag.el-tag--light {
  --el-tag-text-color: var(--bs-color-semantic-info);
  --el-tag-bg-color: var(--bs-color-semantic-info-soft);
  --el-tag-border-color: color-mix(in srgb, var(--bs-color-semantic-info) 35%, transparent);
}

html[data-theme='dark'] .status-tag.el-tag--success.el-tag--light {
  --el-tag-text-color: var(--bs-color-semantic-success);
  --el-tag-bg-color: var(--bs-color-semantic-success-soft);
  --el-tag-border-color: color-mix(in srgb, var(--bs-color-semantic-success) 35%, transparent);
}

html[data-theme='dark'] .status-tag.el-tag--warning.el-tag--light {
  --el-tag-text-color: var(--bs-color-semantic-warning);
  --el-tag-bg-color: var(--bs-color-semantic-warning-soft);
  --el-tag-border-color: color-mix(in srgb, var(--bs-color-semantic-warning) 35%, transparent);
}

html[data-theme='dark'] .status-tag.el-tag--danger.el-tag--light {
  --el-tag-text-color: var(--bs-color-semantic-danger);
  --el-tag-bg-color: var(--bs-color-semantic-danger-soft);
  --el-tag-border-color: color-mix(in srgb, var(--bs-color-semantic-danger) 35%, transparent);
}

html[data-theme='dark'] .status-tag.el-tag--primary.el-tag--light {
  --el-tag-text-color: var(--bs-color-brand-primary);
  --el-tag-bg-color: var(--bs-color-brand-primary-soft);
  --el-tag-border-color: color-mix(in srgb, var(--bs-color-brand-primary) 35%, transparent);
}
</style>
