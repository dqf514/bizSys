<script setup lang="ts">
import { computed } from 'vue'
import { Delete, Plus } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import type { OaColumn, OaField } from '@/api/types'
import { evalFormula } from '../formLogic'
import OaControl from './OaControl.vue'

const props = withDefaults(
  defineProps<{ field: OaField; fields: OaField[]; formData: Record<string, unknown>; modelValue?: unknown; disabled?: boolean }>(),
  { disabled: false },
)
const emit = defineEmits<{ 'update:modelValue': [Record<string, unknown>[]] }>()
const { t } = useI18n()
const rows = computed<Record<string, unknown>[]>(() => (Array.isArray(props.modelValue) ? (props.modelValue as Record<string, unknown>[]) : []))
const columns = computed(() => props.field.columns ?? [])
const maxRows = computed(() => Number(props.field.props?.maxRows ?? 50))
const showSummary = computed(() => props.field.props?.showSummary !== false)
const summaryColumns = computed(() => columns.value.filter((column) => ['money', 'plain_amount'].includes(column.type)))

function amount(value: unknown): number {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    const money = value as Record<string, unknown>
    return Number(money.rmb_amount ?? money.amount ?? 0) || 0
  }
  return Number(value) || 0
}

function total(key: string): number {
  return rows.value.reduce((sum, row) => sum + amount(row[key]), 0)
}

function recalc(row: Record<string, unknown>): Record<string, unknown> {
  const next = { ...row }
  for (const column of columns.value) {
    if (column.type === 'formula') {
      next[column.key] = evalFormula(String(column.props?.expression ?? column.props?.formula ?? ''), next)
    }
  }
  return next
}

function addRow() {
  if (rows.value.length >= maxRows.value) return
  const row: Record<string, unknown> = {}
  for (const column of columns.value) {
    row[column.key] = column.defaultValue ?? (['checkbox', 'multi_select', 'file', 'image', 'smart_receipt'].includes(column.type) ? [] : '')
  }
  emit('update:modelValue', [...rows.value, recalc(row)])
}

function removeRow(index: number) {
  emit('update:modelValue', rows.value.filter((_, i) => i !== index))
}

function setCell(index: number, key: string, value: unknown) {
  emit('update:modelValue', rows.value.map((row, i) => (i === index ? recalc({ ...row, [key]: value }) : row)))
}

function patchRow(index: number, patch: Record<string, unknown>) {
  emit('update:modelValue', rows.value.map((row, i) => (i === index ? recalc({ ...row, ...patch }) : row)))
}

function columnSpan(column: OaColumn): string {
  const span = Number(column.props?.span ?? 12)
  return `${Math.max(6, Math.min(24, span)) / 24 * 100}%`
}
</script>

<template>
  <div class="detail-field">
    <el-empty v-if="!columns.length" :description="t('oa.form.tableNoColumns')" :image-size="48" />
    <template v-else>
      <div v-for="(row, rowIndex) in rows" :key="rowIndex" class="detail-row">
        <div class="detail-row-index">{{ rowIndex + 1 }}</div>
        <div class="detail-cells">
          <el-form-item
            v-for="column in columns"
            :key="column.key"
            :label="column.label"
            :required="column.required"
            :style="{ flexBasis: columnSpan(column) }"
            class="detail-cell"
          >
            <OaControl
              :field="(column as OaField)"
              :fields="fields"
              :model-value="row[column.key]"
              :form-data="row"
              :disabled="disabled || column.type === 'formula'"
              @update:model-value="setCell(rowIndex, column.key, $event)"
              @apply-data="patchRow(rowIndex, $event)"
            />
          </el-form-item>
        </div>
        <el-button
          v-if="!disabled"
          type="danger"
          plain
          circle
          :icon="Delete"
          :aria-label="t('common.action.delete')"
          @click="removeRow(rowIndex)"
        />
      </div>
      <el-button v-if="!disabled && rows.length < maxRows" type="primary" plain :icon="Plus" @click="addRow">
        {{ t('oa.form.tableAddRow') }}
      </el-button>
      <div v-if="showSummary && summaryColumns.length" class="detail-summary">
        <span v-for="column in summaryColumns" :key="column.key">
          {{ t('oa.form.columnTotal', { label: column.label, value: total(column.key).toFixed(2) }) }}
        </span>
      </div>
    </template>
  </div>
</template>

<style scoped>
.detail-field {
  width: 100%;
  min-width: 0;
}

.detail-row {
  display: flex;
  align-items: flex-start;
  gap: var(--bs-space-2);
  padding: var(--bs-space-3);
  margin-bottom: var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-fill-lighter);
}

.detail-row-index {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  flex: none;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-brand-primary);
  font-size: var(--bs-typography-font-size-xs);
}

.detail-cells {
  display: flex;
  flex: 1;
  flex-wrap: wrap;
  gap: 0 var(--bs-space-3);
  min-width: 0;
}

.detail-cell {
  flex: 1 1 50%;
  min-width: 180px;
}

.detail-summary {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: var(--bs-space-4);
  padding-top: var(--bs-space-2);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 600;
}

@media (max-width: 767px) {
  .detail-row {
    padding: var(--bs-space-2);
  }

  .detail-cell {
    flex-basis: 100% !important;
    min-width: 0;
  }
}
</style>
