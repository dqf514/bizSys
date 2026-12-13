<script setup lang="ts">
/**
 * 有效期徽标（校准证书 / 软件许可的 `statusHint`）。
 *
 * **读时状态**：`ast_calibration.status` / `ast_software_license.status` 只是台账生命周期
 * （`active` / `void`），**没有** `overdue` / `expired` 这类值 —— 有效期到期与否由后端出参
 * 现算（`maint_service._due_hint`），这里只负责把它渲染成徽标。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  /** 后端出参的 `statusHint`（空 = 没填有效期） */
  hint?: string
  /** 资源级 i18n 前缀（`asset.calibration` / `asset.softwareLicense`） */
  ns: string
}>()

const { t, te } = useI18n()

const TYPES: Record<string, 'success' | 'warning' | 'danger' | 'info'> = {
  valid: 'success',
  active: 'success',
  due_soon: 'warning',
  renew_due: 'warning',
  overdue: 'danger',
  expired: 'danger',
}

const type = computed(() => TYPES[props.hint ?? ''] ?? 'info')

const text = computed(() => {
  const hint = props.hint ?? ''
  if (!hint) return '-'
  const key = `${props.ns}.hint.${hint}`
  return te(key) ? t(key) : hint
})
</script>

<template>
  <el-tag v-if="props.hint" size="small" effect="light" round :type="type">{{ text }}</el-tag>
  <span v-else>-</span>
</template>
