<script setup lang="ts">
/**
 * KPI 数值块（模型中心 0.39.0）。
 *
 * 只负责「标签 + 数值 + 单位」这一种排版，标签与数值由调用方给（口径文案与状态词
 * 一律来自服务端 / i18n，本组件不写死任何文案）。
 */
withDefaults(
  defineProps<{
    label: string
    value: string | number
    unit?: string
    /** 语义色：default / success / warning / danger */
    tone?: 'default' | 'success' | 'warning' | 'danger'
    hint?: string
  }>(),
  {
    unit: '',
    tone: 'default',
    hint: '',
  },
)
</script>

<template>
  <div class="kpi-tile">
    <div class="kpi-label">{{ label }}</div>
    <div class="kpi-value" :class="`is-${tone}`">
      {{ value }}<span v-if="unit" class="kpi-unit">{{ unit }}</span>
    </div>
    <div v-if="hint" class="kpi-hint">{{ hint }}</div>
  </div>
</template>

<style scoped>
.kpi-tile {
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  padding: var(--bs-space-3);
}

.kpi-label {
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
}

.kpi-value {
  margin-top: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xxl);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.kpi-value.is-success {
  color: var(--bs-color-semantic-success);
}

.kpi-value.is-warning {
  color: var(--bs-color-semantic-warning);
}

.kpi-value.is-danger {
  color: var(--bs-color-semantic-danger);
}

.kpi-unit {
  margin-left: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 400;
  color: var(--bs-color-fg-muted);
}

.kpi-hint {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
