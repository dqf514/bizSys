<script setup lang="ts">
/**
 * 工装寿命占用条（`lifeRate` / `lifeHint`，**读时算**，库里不落）。
 *
 * `lifeUses = 0` 表示不限次数 —— 后端出参 `lifeRate` 为 `null`，此时只显示「不限」。
 * 超额定（`over_limit`）的工装不能再验证投用（后端守卫），条本身用 danger 提示。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps<{
  /** 占用百分比（0–100，可 > 100；null = 不限次数） */
  rate?: number | null
  /** `ok` / `near_limit` / `over_limit` */
  hint?: string
  /** 资源级 i18n 前缀（`asset.fixture`） */
  ns: string
}>()

const { t, te } = useI18n()

const HINT_TYPE: Record<string, 'success' | 'warning' | 'danger'> = {
  ok: 'success',
  near_limit: 'warning',
  over_limit: 'danger',
}

const limited = computed(() => props.rate !== null && props.rate !== undefined)
const percent = computed(() => (limited.value ? Math.min(100, Number(props.rate)) : 0))
const status = computed<'' | 'success' | 'warning' | 'exception'>(() => {
  if (props.hint === 'over_limit') return 'exception'
  if (props.hint === 'near_limit') return 'warning'
  return 'success'
})
const hintText = computed(() => {
  const hint = props.hint ?? ''
  if (!hint) return ''
  const key = `${props.ns}.hint.${hint}`
  return te(key) ? t(key) : hint
})
</script>

<template>
  <div v-if="limited" class="life-bar">
    <el-progress :percentage="percent" :status="status" :show-text="false" class="life-bar-track" />
    <span class="life-bar-text">{{ `${Number(props.rate).toFixed(1)}%` }}</span>
    <el-tag v-if="hintText" size="small" effect="light" round :type="HINT_TYPE[props.hint ?? ''] ?? 'info'">
      {{ hintText }}
    </el-tag>
  </div>
  <el-tag v-else size="small" effect="plain" type="info">{{ t(`${props.ns}.hint.unlimited`) }}</el-tag>
</template>

<style scoped>
.life-bar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  min-width: 0;
}

.life-bar-track {
  flex: 1 1 auto;
  min-width: 60px;
}

.life-bar-text {
  flex: none;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
