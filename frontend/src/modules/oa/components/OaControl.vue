<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import type { OaField, OaResourceItem, OaResourceValue } from '@/api/types'
import { listDepts } from '@/api/admin'
import { useDict } from '@/composables/useDict'
import { getOaRecordSetRecords } from '@/api/oa'
import { calcLeaveDays } from '../formLogic'
import UserSelect from '@/components/form/UserSelect.vue'
import ResourcePicker from './ResourcePicker.vue'
import OaAttachmentField from './OaAttachmentField.vue'
import SmartReceiptField from './SmartReceiptField.vue'
import RecordSetField from './RecordSetField.vue'
import RelatedFormField from './RelatedFormField.vue'
import MoneyField from './MoneyField.vue'

const props = withDefaults(
  defineProps<{
    field: OaField
    modelValue?: unknown
    fields: OaField[]
    formData: Record<string, unknown>
    disabled?: boolean
  }>(),
  { disabled: false },
)
const emit = defineEmits<{
  'update:modelValue': [unknown]
  pick: [OaResourceItem | null]
  'apply-data': [Record<string, unknown>]
}>()
const { t } = useI18n()
const { options: loadDictOptions } = useDict()
const dictOptions = ref<{ label: string; value: string }[]>([])
const deptOptions = ref<{ id: number; name: string }[]>([])
const field = computed(() => props.field)
const multiple = computed(() => field.value.multiple || field.value.props?.multiple === true)
const autoDaysTarget = computed(() =>
  props.fields.some((item) => item.type === 'daterange' && item.props?.autoDaysKey === field.value.key),
)
const optionList = computed(() => {
  if (field.value.optionsSource === 'dict') return dictOptions.value
  let options = (field.value.options ?? []).map((value) => ({ label: value, value }))
  const cascade = field.value.cascade
  if (cascade?.parent) {
    const parent = props.formData[cascade.parent]
    const allowed = cascade.map?.[parent == null ? '' : String(parent)]
    if (Array.isArray(allowed)) options = allowed.map((value) => ({ label: value, value }))
  }
  return options
})
const atomicValue = computed<{ kind?: string; detail?: string; hours?: number }>(() => {
  return props.modelValue && typeof props.modelValue === 'object' && !Array.isArray(props.modelValue)
    ? (props.modelValue as { kind?: string; detail?: string; hours?: number })
    : {}
})
const refOptions = computed(() => {
  if (field.value.refType) return [field.value.refType]
  return field.value.type === 'hr_ref'
    ? ['onboard', 'regular', 'transfer', 'resign']
    : ['attendance', 'vacation', 'punch']
})
const dateRange = computed(() => {
  const raw = props.modelValue
  if (Array.isArray(raw)) return { start: raw[0] ?? '', end: raw[1] ?? '', startHalf: 'am', endHalf: 'pm' }
  if (raw && typeof raw === 'object') {
    const value = raw as Record<string, unknown>
    return {
      start: String(value.start ?? ''),
      end: String(value.end ?? ''),
      startHalf: String(value.startHalf ?? 'am'),
      endHalf: String(value.endHalf ?? 'pm'),
    }
  }
  return { start: '', end: '', startHalf: 'am', endHalf: 'pm' }
})

onMounted(async () => {
  if (field.value.optionsSource === 'dict' && field.value.dictType) {
    dictOptions.value = await loadDictOptions(field.value.dictType)
  }
  if (field.value.optionsSource === 'option_set' && field.value.props?.optionSetCode) {
    const result = await getOaRecordSetRecords(String(field.value.props.optionSetCode))
    const labelKey = String(field.value.props.optionLabelField ?? result.columns[0]?.key ?? '')
    dictOptions.value = result.records.map((record) => ({
      label: String(record.data[labelKey] ?? record.label ?? record.rowCode),
      value: String(record.data[labelKey] ?? record.rowCode),
    }))
  }
  if (field.value.type === 'dept_picker') {
    try {
      const result = await listDepts()
      const rows = Array.isArray(result) ? result : ((result as { items?: unknown[] }).items ?? [])
      deptOptions.value = (rows as { id: number; name: string }[]).map((dept) => ({ id: dept.id, name: dept.name }))
    } catch {
      deptOptions.value = []
    }
  }
})

function update(value: unknown) {
  emit('update:modelValue', value)
}

/** props.min/max → el-input-number 边界。非数值/缺失返回 undefined（不限制）。
 *  服务端 `_validate_value` 同样按 props 强制校验，前端只是把边界即时呈现给用户。 */
function numBound(value: unknown): number | undefined {
  if (value === null || value === undefined || value === '') return undefined
  const n = Number(value)
  return Number.isFinite(n) ? n : undefined
}

function setAtomic(patch: Record<string, unknown>) {
  update({ ...atomicValue.value, ...patch })
}

function calcDaysFor(start: string, end: string, startHalf: string, endHalf: string): number {
  return (
    calcLeaveDays(
      start,
      end,
      field.value.props?.halfDay === true,
      field.value.props?.countWorkdays === true,
      startHalf,
      endHalf,
    ) ?? 0
  )
}

function setDateRange(dates: [string, string] | null) {
  const halfDay = field.value.props?.halfDay === true
  const autoDaysKey = String(field.value.props?.autoDaysKey ?? '')
  if (!dates || !dates[0] || !dates[1]) {
    update(halfDay || autoDaysKey ? null : [])
    if (autoDaysKey) emit('apply-data', { [autoDaysKey]: null })
    return
  }
  const [start, end] = dates
  const value: Record<string, unknown> = { ...dateRange.value, start, end }
  const days = calcDaysFor(start, end, String(value.startHalf || 'am'), String(value.endHalf || 'pm'))
  value.days = days
  update(halfDay || autoDaysKey || field.value.props?.countWorkdays ? value : [start, end])
  if (autoDaysKey) emit('apply-data', { [autoDaysKey]: days })
}

function applyDaysToDraft(next: Record<string, unknown>) {
  const autoDaysKey = String(field.value.props?.autoDaysKey ?? '')
  if (next.start && next.end) {
    const days = calcDaysFor(
      String(next.start),
      String(next.end),
      String(next.startHalf || 'am'),
      String(next.endHalf || 'pm'),
    )
    next.days = days
    if (autoDaysKey) emit('apply-data', { [autoDaysKey]: days })
  } else if (autoDaysKey) {
    emit('apply-data', { [autoDaysKey]: null })
  }
}

function setHalfDate(key: 'start' | 'end', value: string) {
  const next: Record<string, unknown> = { ...dateRange.value, [key]: value }
  if (next.start && next.end && String(next.start) > String(next.end)) {
    if (key === 'start') next.end = next.start
    else next.start = next.end
  }
  applyDaysToDraft(next)
  update(next)
}

function setHalf(key: 'startHalf' | 'endHalf', value: string) {
  const next: Record<string, unknown> = { ...dateRange.value, [key]: value }
  applyDaysToDraft(next)
  update(next)
}

function onResourcePick(item: OaResourceItem | null) {
  emit('pick', item)
}
</script>

<template>
  <el-input
    v-if="field.type === 'text'"
    :model-value="String(modelValue ?? '')"
    :placeholder="field.placeholder"
    :maxlength="field.maxlength ?? undefined"
    :disabled="disabled"
    clearable
    @update:model-value="update($event)"
  />
  <el-input
    v-else-if="field.type === 'textarea'"
    :model-value="String(modelValue ?? '')"
    type="textarea"
    :rows="3"
    :placeholder="field.placeholder"
    :maxlength="field.maxlength ?? undefined"
    :disabled="disabled"
    show-word-limit
    @update:model-value="update($event)"
  />
  <el-input-number
    v-else-if="field.type === 'number' || field.type === 'plain_amount'"
    :model-value="(modelValue as number) ?? undefined"
    :disabled="disabled || (field.type === 'number' && autoDaysTarget)"
    :precision="field.type === 'plain_amount' ? Number(field.props?.precision ?? 2) : (field.props?.precision as number | undefined)"
    :step="Number(field.props?.step ?? 1)"
    :min="numBound(field.props?.min)"
    :max="numBound(field.props?.max)"
    controls-position="right"
    class="control-number"
    @update:model-value="update($event ?? null)"
  />
  <MoneyField
    v-else-if="field.type === 'money'"
    :model-value="modelValue"
    :disabled="disabled"
    :precision="Number(field.props?.precision ?? 2)"
    @update:model-value="update($event)"
  />
  <el-date-picker
    v-else-if="field.type === 'date'"
    :model-value="String(modelValue ?? '')"
    type="date"
    value-format="YYYY-MM-DD"
    :placeholder="field.placeholder || t('common.form.placeholderSelect')"
    :disabled="disabled"
    class="control-full"
    @update:model-value="update($event ?? '')"
  />
  <el-date-picker
    v-else-if="field.type === 'datetime'"
    :model-value="String(modelValue ?? '')"
    type="datetime"
    value-format="YYYY-MM-DD HH:mm:ss"
    :placeholder="field.placeholder || t('common.form.placeholderSelect')"
    :disabled="disabled"
    class="control-full"
    @update:model-value="update($event ?? '')"
  />
  <el-time-picker
    v-else-if="field.type === 'time'"
    :model-value="String(modelValue ?? '')"
    value-format="HH:mm:ss"
    :placeholder="field.placeholder || t('common.form.placeholderSelect')"
    :disabled="disabled"
    class="control-full"
    @update:model-value="update($event ?? '')"
  />
  <div v-else-if="field.type === 'daterange'" class="date-range-control" :class="{ 'is-half-day': field.props?.halfDay }">
    <template v-if="field.props?.halfDay">
      <el-date-picker
        :model-value="dateRange.start"
        type="date"
        value-format="YYYY-MM-DD"
        :placeholder="t('common.form.placeholderSelect')"
        :disabled="disabled"
        class="half-date-picker"
        @update:model-value="setHalfDate('start', String($event ?? ''))"
      />
      <el-select
        class="half-select"
        :model-value="dateRange.startHalf"
        :disabled="disabled"
        @update:model-value="setHalf('startHalf', String($event))"
      >
        <el-option :label="t('oa.form.am')" value="am" />
        <el-option :label="t('oa.form.pm')" value="pm" />
      </el-select>
      <span class="half-sep">-</span>
      <el-date-picker
        :model-value="dateRange.end"
        type="date"
        value-format="YYYY-MM-DD"
        :placeholder="t('common.form.placeholderSelect')"
        :disabled="disabled"
        class="half-date-picker"
        @update:model-value="setHalfDate('end', String($event ?? ''))"
      />
      <el-select
        class="half-select"
        :model-value="dateRange.endHalf"
        :disabled="disabled"
        @update:model-value="setHalf('endHalf', String($event))"
      >
        <el-option :label="t('oa.form.am')" value="am" />
        <el-option :label="t('oa.form.pm')" value="pm" />
      </el-select>
    </template>
    <el-date-picker
      v-else
      :model-value="dateRange.start && dateRange.end ? [dateRange.start, dateRange.end] : []"
      type="daterange"
      value-format="YYYY-MM-DD"
      :disabled="disabled"
      class="control-full"
      @update:model-value="setDateRange($event as [string, string] | null)"
    />
  </div>
  <el-select
    v-else-if="field.type === 'select' || field.type === 'multi_select'"
    :model-value="field.type === 'multi_select' ? ((modelValue as string[]) ?? []) : String(modelValue ?? '')"
    :multiple="field.type === 'multi_select'"
    collapse-tags
    collapse-tags-tooltip
    :placeholder="field.placeholder || t('common.form.placeholderSelect')"
    :disabled="disabled"
    clearable
    filterable
    class="control-full"
    @update:model-value="update($event)"
  >
    <el-option v-for="option in optionList" :key="option.value" :label="option.label" :value="option.value" />
  </el-select>
  <el-radio-group
    v-else-if="field.type === 'radio'"
    :model-value="String(modelValue ?? '')"
    :disabled="disabled"
    @update:model-value="update($event)"
  >
    <el-radio v-for="option in optionList" :key="option.value" :value="option.value">{{ option.label }}</el-radio>
  </el-radio-group>
  <el-checkbox-group
    v-else-if="field.type === 'checkbox'"
    :model-value="(modelValue as string[]) ?? []"
    :disabled="disabled"
    @update:model-value="update($event)"
  >
    <el-checkbox v-for="option in optionList" :key="option.value" :value="option.value">{{ option.label }}</el-checkbox>
  </el-checkbox-group>
  <el-switch
    v-else-if="field.type === 'switch'"
    :model-value="Boolean(modelValue)"
    :disabled="disabled"
    @update:model-value="update(Boolean($event))"
  />
  <el-input
    v-else-if="field.type === 'email'"
    :model-value="String(modelValue ?? '')"
    type="email"
    inputmode="email"
    :placeholder="field.placeholder"
    :disabled="disabled"
    clearable
    @update:model-value="update($event)"
  />
  <el-input
    v-else-if="field.type === 'phone'"
    :model-value="String(modelValue ?? '')"
    inputmode="tel"
    maxlength="11"
    :placeholder="field.placeholder"
    :disabled="disabled"
    clearable
    @update:model-value="update($event)"
  />
  <el-input
    v-else-if="field.type === 'location'"
    :model-value="String(modelValue ?? '')"
    :placeholder="field.placeholder"
    :maxlength="field.maxlength ?? undefined"
    :disabled="disabled"
    clearable
    @update:model-value="update($event)"
  />
  <UserSelect
    v-else-if="field.type === 'user' || field.type === 'contact'"
    :model-value="(modelValue as number | number[] | null) ?? null"
    :multiple="multiple"
    :role="String(field.props?.userRole ?? '')"
    :dept-id="
      field.props?.userDeptId !== null && field.props?.userDeptId !== undefined && field.props?.userDeptId !== ''
        ? Number(field.props?.userDeptId)
        : null
    "
    :placeholder="field.placeholder"
    :disabled="disabled"
    class="control-full"
    @update:model-value="update($event)"
  />
  <el-select
    v-else-if="field.type === 'dept_picker'"
    :model-value="multiple ? ((modelValue as number[]) ?? []) : ((modelValue as number) ?? null)"
    :multiple="multiple"
    collapse-tags
    collapse-tags-tooltip
    filterable
    clearable
    :placeholder="field.placeholder || t('common.form.placeholderSelect')"
    :disabled="disabled"
    class="control-full"
    @update:model-value="update($event)"
  >
    <el-option v-for="option in deptOptions" :key="option.id" :label="option.name" :value="option.id" />
  </el-select>
  <OaAttachmentField
    v-else-if="field.type === 'file' || field.type === 'image'"
    :model-value="modelValue"
    :disabled="disabled"
    :image-only="field.type === 'image'"
    :max-count="Number(field.props?.maxCount ?? (field.props?.allowMultiple === false ? 1 : 20))"
    :accept="String(field.props?.accept ?? '')"
    @update:model-value="update($event)"
  />
  <SmartReceiptField
    v-else-if="field.type === 'smart_receipt'"
    :field="field"
    :fields="fields"
    :model-value="modelValue"
    :form-data="formData"
    :disabled="disabled"
    @update:model-value="update($event)"
    @apply-data="emit('apply-data', $event)"
  />
  <ResourcePicker
    v-else-if="field.type === 'resource'"
    :model-value="(modelValue as OaResourceValue) ?? null"
    :resource="field.resource ?? ''"
    :placeholder="field.placeholder"
    :disabled="disabled"
    @update:model-value="update($event)"
    @pick="onResourcePick"
  />
  <RelatedFormField
    v-else-if="field.type === 'related_form'"
    :field="field"
    :model-value="modelValue"
    :disabled="disabled"
    @update:model-value="update($event)"
    @pick="onResourcePick"
  />
  <RecordSetField
    v-else-if="field.type === 'record_set'"
    :field="field"
    :model-value="modelValue"
    :disabled="disabled"
    @update:model-value="update($event)"
  />
  <el-input
    v-else-if="field.type === 'serial_no'"
    :model-value="String(modelValue ?? '')"
    :placeholder="t('oa.form.serialPending')"
    disabled
  />
  <el-input-number
    v-else-if="field.type === 'formula'"
    :model-value="(modelValue as number) ?? undefined"
    :precision="Number(field.props?.precision ?? 2)"
    disabled
    class="control-full"
  />
  <div v-else-if="field.type === 'attendance' || field.type === 'hr_ref'" class="atomic-box">
    <el-select
      :model-value="atomicValue.kind ?? ''"
      :placeholder="t('oa.form.atomicType')"
      :disabled="disabled"
      clearable
      @update:model-value="setAtomic({ kind: String($event ?? '') })"
    >
      <el-option v-for="kind in refOptions" :key="kind" :value="kind" :label="t(`oa.refType.${kind}`)" />
    </el-select>
    <el-input
      :model-value="atomicValue.detail ?? ''"
      :placeholder="t('oa.form.atomicDetail')"
      :disabled="disabled"
      @update:model-value="setAtomic({ detail: String($event ?? '') })"
    />
    <el-input-number
      :model-value="atomicValue.hours ?? undefined"
      :min="0"
      :precision="2"
      :placeholder="t('oa.form.atomicHours')"
      :disabled="disabled"
      @update:model-value="setAtomic({ hours: $event === undefined ? undefined : Number($event) })"
    />
  </div>
  <el-input v-else :model-value="String(modelValue ?? '')" :disabled="disabled" @update:model-value="update($event)" />
</template>

<style scoped>
.control-full {
  width: 100%;
}

.control-number {
  width: min(100%, 240px);
}

.date-range-control {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  width: 100%;
  min-width: 0;
}

.date-range-control > :first-child {
  flex: 1 1 260px;
  min-width: 0;
}

.date-range-control > .half-date-picker {
  flex: 1 1 140px;
  min-width: 120px;
  width: auto;
}

.date-range-control > .half-select {
  flex: 0 0 88px;
  width: 88px;
}

.half-sep {
  flex: none;
  color: var(--bs-color-fg-muted);
}

.atomic-box {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  width: 100%;
}

.atomic-box > :first-child {
  width: 160px;
  flex: none;
}

.atomic-box > :nth-child(2) {
  flex: 1;
  min-width: 0;
}

.atomic-box > :last-child {
  width: 160px;
  flex: none;
}

@media (max-width: 767px) {
  .date-range-control,
  .atomic-box {
    flex-wrap: wrap;
  }

  .date-range-control.is-half-day {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 88px;
  }

  .half-sep {
    display: none;
  }
}
</style>
