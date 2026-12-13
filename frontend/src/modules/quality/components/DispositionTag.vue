<script setup lang="ts">
/**
 * 不合格处置徽标（检验单的 `ncHandling` / NCR 的 `disposition`）。
 *
 * 六个处置码在两个资源里是同一套（`modelcenter` 侧共用 `DISPOSITIONS`）：
 * 报废 / 退货是终局处置（danger），让步接收 / 降级使用要留痕（warning），
 * 返工 / 返修还有后续（info）。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  /** 处置码（空 = 未处置） */
  value?: string
  /** 资源级 i18n 前缀（`quality.inspection` / `quality.ncr`） */
  ns: string
}>()

const { t, te } = useI18n()

const TYPES: Record<string, 'danger' | 'warning' | 'info'> = {
  scrap: 'danger',
  return: 'danger',
  concession: 'warning',
  downgrade: 'warning',
  rework: 'info',
  repair: 'info',
}

const type = computed(() => TYPES[props.value ?? ''] ?? 'info')

const text = computed(() => {
  const code = props.value ?? ''
  if (!code) return '-'
  const key = `${props.ns}.option.disposition.${code}`
  if (te(key)) return t(key)
  const fallback = `${props.ns}.option.nc_handling.${code}`
  return te(fallback) ? t(fallback) : code
})
</script>

<template>
  <el-tag v-if="props.value" size="small" effect="light" round :type="type">{{ text }}</el-tag>
  <span v-else>-</span>
</template>
