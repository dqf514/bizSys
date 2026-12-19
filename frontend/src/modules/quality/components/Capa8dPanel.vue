<script setup lang="ts">
/**
 * CAPA 的 8D 报告面板（**只读**，详情态用）。
 *
 * 八个 D 字段本身就在字段规格里（弹窗表单会按 `textarea` 渲染），这里只是把它们按 8D 的
 * 顺序收成一屏、让审核人一眼看完 —— 不重复校验、不写库。编辑仍在弹窗表单里做。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { toCamel } from '@/components/ledger/util'

const props = defineProps<{ row: Record<string, unknown> }>()

const { t, te } = useI18n()

const NS = 'quality.capa'

const STEPS = [
  'd1_team',
  'd2_problem',
  'd3_containment',
  'd4_root_cause',
  'd5_corrective',
  'd6_implement',
  'd7_prevent',
  'd8_closeout',
] as const

const items = computed(() =>
  STEPS.map((key) => ({
    key,
    code: `D${key.slice(1, 2)}`,
    label: te(`${NS}.field.${key}`) ? t(`${NS}.field.${key}`) : key,
    text: String(props.row[toCamel(key)] ?? ''),
  })),
)
</script>

<template>
  <section class="capa-8d">
    <div class="capa-8d-title">{{ t('quality.capa.panel8d') }}</div>
    <div class="capa-8d-grid">
      <div v-for="it in items" :key="it.key" class="capa-8d-item">
        <div class="capa-8d-head">
          <span class="capa-8d-code">{{ it.code }}</span>
          <span class="capa-8d-label">{{ it.label }}</span>
        </div>
        <div class="capa-8d-text">{{ it.text || '-' }}</div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.capa-8d {
  margin-top: var(--bs-space-3);
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.capa-8d-title {
  margin-bottom: var(--bs-space-2);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.capa-8d-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: var(--bs-space-2);
}

.capa-8d-item {
  padding: var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-sm);
  background: var(--bs-color-bg-app);
}

.capa-8d-head {
  display: flex;
  align-items: baseline;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-1);
}

.capa-8d-code {
  font-weight: 700;
  color: var(--bs-color-brand-primary);
}

.capa-8d-label {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.capa-8d-text {
  white-space: pre-wrap;
  word-break: break-word;
  color: var(--bs-color-fg-default);
}
</style>
