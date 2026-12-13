<script setup lang="ts">
/**
 * 状态分布条（模型中心 0.39.0）。
 *
 * 状态词一律用服务端下发的 `statusText`（前端不复制一份中文状态词，否则两份真相会漂）。
 * 条宽按**当前最大项**归一（不是按合计），这样小分类不会被压成看不见的一条。
 */
import { computed } from 'vue'
import type { McStatusRow } from '@/api/types'

const props = withDefaults(
  defineProps<{
    rows: McStatusRow[]
    /** 空态文案由调用方给 */
    emptyText: string
    /** 计数后缀（如「条」） */
    unit?: string
  }>(),
  {
    unit: '',
  },
)

interface BarRow {
  status: string
  label: string
  count: number
  width: string
}

const bars = computed<BarRow[]>(() => {
  const max = Math.max(0, ...props.rows.map((r) => Number(r.count) || 0))
  return props.rows.map((r) => {
    const count = Number(r.count) || 0
    return {
      status: r.status,
      label: r.statusText || r.status,
      count,
      width: max > 0 ? `${Math.min(100, Math.round((count / max) * 100))}%` : '0%',
    }
  })
})
</script>

<template>
  <div class="status-bars">
    <div v-if="!bars.length" class="status-bars-empty">{{ props.emptyText }}</div>
    <div v-for="bar in bars" :key="bar.status" class="status-bar">
      <span class="status-bar-label">{{ bar.label }}</span>
      <span class="status-bar-track"><span class="status-bar-fill" :style="{ width: bar.width }" /></span>
      <span class="status-bar-count">{{ bar.count }}<span v-if="props.unit">{{ props.unit }}</span></span>
    </div>
  </div>
</template>

<style scoped>
.status-bars {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.status-bars-empty {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.status-bar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-sm);
}

.status-bar-label {
  flex: 0 0 120px;
  color: var(--bs-color-fg-secondary);
}

.status-bar-track {
  flex: 1;
  min-width: 60px;
  height: 8px;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-fill-lighter);
  overflow: hidden;
}

.status-bar-fill {
  display: block;
  height: 100%;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-chart-3);
}

.status-bar-count {
  min-width: 64px;
  text-align: right;
  color: var(--bs-color-fg-default);
}

@media (max-width: 767px) {
  .status-bar-label {
    flex-basis: 88px;
  }
}
</style>
