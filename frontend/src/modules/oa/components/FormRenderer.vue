<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { ElMessage } from 'element-plus'
import type { FormInstance, FormItemRule } from 'element-plus'
import { Bottom, CopyDocument, Delete, Rank, Top } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import type { OaField, OaFormSection, OaResourceItem } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { evalConditionGroup, evalFormula, isEmptyValue, isFieldReadonly, isFieldRequired, isFieldVisible, isFormulaBroken } from '../formLogic'
import OaControl from './OaControl.vue'
import DetailField from './DetailField.vue'
import LeaveCalendarField from './LeaveCalendarField.vue'
import { fieldSpanBasis } from './fieldOps'

const props = withDefaults(
  defineProps<{
    fields: OaField[]
    sections?: OaFormSection[]
    modelValue: Record<string, unknown>
    disabled?: boolean
    design?: boolean
    applyContext?: boolean
    selectedKey?: string
    device?: 'desktop' | 'mobile'
    fieldNodeRequired?: Record<string, boolean>
    fieldMustModify?: Record<string, boolean>
  }>(),
  { disabled: false, design: false, applyContext: false, sections: () => [] },
)
const emit = defineEmits<{
  'update:modelValue': [Record<string, unknown>]
  select: [string]
  move: [string, -1 | 1]
  remove: [string]
  duplicate: [string]
  'drop-at': [number, string]
}>()
const { t } = useI18n()
const auth = useAuthStore()
const formRef = ref<FormInstance>()
const dropIdx = ref<number | null>(null)
const collapsed = ref<Record<string, boolean>>({})
const initialSnapshot = ref('{}')
const mobileViewport = useMediaQuery('(max-width: 767px)')
const effectiveDevice = computed(() => props.device ?? (mobileViewport.value ? 'mobile' : 'desktop'))
const LAYOUT_TYPES = ['divider', 'text_block', 'section_title']
const sectionList = computed<OaFormSection[]>(() =>
  props.sections.length ? props.sections : [{ id: 'section_1', title: '', collapsed: false }],
)
const groupedFields = computed(() => {
  const firstId = sectionList.value[0]?.id ?? 'section_1'
  return sectionList.value.map((section) => ({
    section,
    fields: props.fields.filter((field) => (field.sectionId || firstId) === section.id),
  }))
})
const rules = computed(() => {
  const result: Record<string, FormItemRule[]> = {}
  for (const field of props.fields) {
    if (isLayout(field) || !field.key || (!props.design && !visibleOf(field))) continue
    if (requiredOf(field)) result[field.key] = [{ required: true, message: t('common.form.required'), trigger: 'change' }]
    if (field.type === 'email') {
      result[field.key] = [
        ...(result[field.key] ?? []),
        { type: 'email', message: t('oa.form.invalidEmail'), trigger: 'blur' },
      ]
    }
    if (field.type === 'phone') {
      result[field.key] = [
        ...(result[field.key] ?? []),
        { pattern: /^1[3-9]\d{9}$/, message: t('oa.form.invalidPhone'), trigger: 'blur' },
      ]
    }
  }
  return result
})

onMounted(() => {
  initialSnapshot.value = JSON.stringify(props.modelValue)
  const next = { ...props.modelValue }
  let changed = false
  for (const field of props.fields) {
    if (!field.key || next[field.key] !== undefined) continue
    if (['checkbox', 'multi_select', 'file', 'image', 'smart_receipt'].includes(field.type)) {
      next[field.key] = []
      changed = true
    } else if (field.type === 'table') {
      next[field.key] = []
      changed = true
    } else if (field.type === 'switch') {
      next[field.key] = false
      changed = true
    } else if (field.type === 'record_set') {
      next[field.key] = { data: {} }
      changed = true
    }
  }
  if (!props.design && !props.disabled) {
    for (const field of props.fields) {
      if (!field.key || !isEmptyValue(next[field.key])) continue
      if (field.type === 'user' && field.props?.defaultSelf && auth.user?.id) {
        next[field.key] = field.props.multiple ? [auth.user.id] : auth.user.id
        changed = true
      }
      if (field.type === 'dept_picker' && field.props?.defaultPrimaryDept && auth.user?.deptId) {
        next[field.key] = field.props.multiple ? [auth.user.deptId] : auth.user.deptId
        changed = true
      }
    }
  }
  recalc(next)
  if (changed || JSON.stringify(next) !== JSON.stringify(props.modelValue)) emit('update:modelValue', next)
})

function isLayout(field: OaField): boolean {
  return LAYOUT_TYPES.includes(field.type)
}

function fieldId(field: OaField): string {
  return field.id || field.key
}

function linkageMatches(source: OaField, rule: Record<string, unknown>): boolean {
  const actual = props.modelValue[source.key]
  const expected = String(rule.optionValue ?? '')
  if (source.type === 'switch') return (actual ? '1' : '0') === expected
  if (Array.isArray(actual)) return actual.map(String).includes(expected)
  return String(actual ?? '') === expected
}

function linkageVisible(field: OaField): boolean {
  const id = fieldId(field)
  let referenced = false
  for (const source of props.fields) {
    const linkage = source.props?.linkage as { rules?: Record<string, unknown>[] } | undefined
    const rules = linkage?.rules ?? []
    if (!rules.some((rule) => (rule.showFieldIds as string[] | undefined)?.includes(id))) continue
    referenced = true
    if (rules.some((rule) => linkageMatches(source, rule) && (rule.showFieldIds as string[] | undefined)?.includes(id))) {
      return true
    }
  }
  return !referenced
}

function sectionLinkageVisible(section: OaFormSection): boolean {
  let referenced = false
  for (const source of props.fields) {
    const linkage = source.props?.linkage as { rules?: Record<string, unknown>[] } | undefined
    const rules = linkage?.rules ?? []
    if (!rules.some((rule) => (rule.showSectionIds as string[] | undefined)?.includes(section.id))) continue
    referenced = true
    if (rules.some((rule) => linkageMatches(source, rule) && (rule.showSectionIds as string[] | undefined)?.includes(section.id))) {
      return true
    }
  }
  return !referenced
}

function visibleOf(field: OaField): boolean {
  if (props.design) return true
  if (props.applyContext && field.props?.applyHidden) return false
  return field.visible !== false && isFieldVisible(field, props.modelValue) && linkageVisible(field)
}

function visibleSection(section: OaFormSection): boolean {
  if (props.design) return true
  return evalConditionGroup(section.showWhen, props.modelValue) && sectionLinkageVisible(section)
}

function requiredOf(field: OaField): boolean {
  if (props.fieldNodeRequired?.[field.key]) return true
  return props.design ? Boolean(field.required) : isFieldRequired(field, props.modelValue)
}

function readonlyOf(field: OaField): boolean {
  if (props.design) return false
  if (field.readOnly || field.readonly || ['formula', 'serial_no'].includes(field.type)) return true
  return isFieldReadonly(field, props.modelValue)
}

function recalc(data: Record<string, unknown>) {
  for (const field of props.fields) {
    if (field.type === 'formula' && field.key) {
      data[field.key] = evalFormula(field.formula || String(field.props?.expression ?? ''), data)
    }
  }
}

function setVal(key: string, value: unknown) {
  if (props.design) return
  const next = { ...props.modelValue, [key]: value }
  for (const field of props.fields) {
    if (field.cascade?.parent !== key || !field.key || isEmptyValue(next[field.key])) continue
    const allowed = (field.options ?? []).filter((option) => {
      const values = field.cascade?.map?.[String(value ?? '')]
      return !Array.isArray(values) || values.includes(option)
    })
    if (field.type === 'checkbox' && Array.isArray(next[field.key])) {
      next[field.key] = (next[field.key] as unknown[]).filter((item) => allowed.includes(String(item)))
    } else if (!allowed.includes(String(next[field.key]))) {
      next[field.key] = ''
    }
  }
  recalc(next)
  emit('update:modelValue', next)
}

function applyData(patch: Record<string, unknown>) {
  if (props.design) return
  const next = { ...props.modelValue, ...patch }
  recalc(next)
  emit('update:modelValue', next)
}

function onResourcePick(field: OaField, item: OaResourceItem | null) {
  if (props.design) return
  const next = { ...props.modelValue, [field.key]: item ? { id: item.id, name: item.label } : null }
  for (const mapping of field.mappings ?? []) {
    if (mapping.to) next[mapping.to] = item ? (item.fields?.[mapping.from] ?? '') : ''
  }
  recalc(next)
  emit('update:modelValue', next)
}

function onHandleDragStart(event: DragEvent, key: string) {
  event.dataTransfer?.setData('application/x-oa-field', JSON.stringify({ kind: 'move', key }))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move'
}

function onDragOver(event: DragEvent, index: number) {
  event.preventDefault()
  if (event.dataTransfer) event.dataTransfer.dropEffect = 'move'
  dropIdx.value = index
}

function onDrop(event: DragEvent, index: number) {
  event.preventDefault()
  const raw = event.dataTransfer?.getData('application/x-oa-field') ?? ''
  dropIdx.value = null
  if (raw) emit('drop-at', index, raw)
}

async function validate(): Promise<boolean> {
  const valid = formRef.value ? await formRef.value.validate().catch(() => false) : true
  if (!valid) return false
  // 公式「配了表达式但求不出值」→ 后端 _compute_formulas 会抛 62003 拒绝提交，
  // 前端同口径提前拦下并指明是哪一列，避免用户提交后才吃一个看不懂的错误码。
  for (const field of props.fields) {
    if (!visibleOf(field)) continue
    if (field.type === 'formula' && field.key) {
      const expr = field.formula || String(field.props?.expression ?? '')
      if (isFormulaBroken(expr, props.modelValue)) {
        ElMessage.error(t('oa.form.formulaError', { label: field.label || field.key }))
        return false
      }
    }
    if (field.type === 'table' && Array.isArray(props.modelValue[field.key])) {
      const rows = props.modelValue[field.key] as Record<string, unknown>[]
      for (const column of field.columns ?? []) {
        if (column.type !== 'formula' || !column.key) continue
        const expr = String(column.props?.expression ?? column.props?.formula ?? '')
        if (rows.some((row) => row && typeof row === 'object' && isFormulaBroken(expr, row))) {
          ElMessage.error(
            t('oa.form.formulaErrorDetail', { label: field.label || field.key, column: column.label || column.key }),
          )
          return false
        }
      }
    }
  }
  for (const field of props.fields) {
    if (!visibleOf(field) || readonlyOf(field)) continue
    if (props.fieldMustModify?.[field.key]) {
      const initial = JSON.parse(initialSnapshot.value) as Record<string, unknown>
      if (JSON.stringify(initial[field.key]) === JSON.stringify(props.modelValue[field.key])) {
        ElMessage.warning(t('oa.form.mustModify', { label: field.label }))
        return false
      }
    }
    if (field.type === 'table' && visibleOf(field)) {
      const rows = Array.isArray(props.modelValue[field.key]) ? (props.modelValue[field.key] as Record<string, unknown>[]) : []
      for (const column of field.columns ?? []) {
        if (!column.required) continue
        const missing = rows.some((row) => isEmptyValue(row[column.key]))
        if ((requiredOf(field) && !rows.length) || missing) {
          ElMessage.warning(t('oa.form.detailRequired', { label: column.label }))
          return false
        }
      }
    }
  }
  return true
}

defineExpose({ validate })
</script>

<template>
  <el-form
    ref="formRef"
    :model="modelValue"
    :rules="rules"
    :label-position="effectiveDevice === 'mobile' ? 'top' : 'left'"
    label-width="110px"
    :disabled="design || disabled"
    class="fr-form"
  >
    <section v-for="group in groupedFields" v-show="visibleSection(group.section)" :key="group.section.id" class="fr-section">
      <button
        v-if="group.section.title"
        type="button"
        class="fr-section-title"
        :aria-expanded="!collapsed[group.section.id]"
        @click="collapsed[group.section.id] = !collapsed[group.section.id]"
      >
        <span>{{ group.section.title }}</span>
        <span>{{ collapsed[group.section.id] ? '+' : '−' }}</span>
      </button>
      <div v-show="!collapsed[group.section.id]" class="fr-section-fields">
        <div
          v-for="(field, fieldIndex) in group.fields"
          v-show="visibleOf(field)"
          :key="field.id || field.key || `${group.section.id}-${fieldIndex}`"
          class="fr-item"
          :class="{
            'fr-design': design,
            'fr-active': design && selectedKey === field.key,
            'fr-drop': design && dropIdx === fieldIndex,
            'fr-mobile': effectiveDevice === 'mobile',
          }"
          :style="{ flexBasis: fieldSpanBasis(field, effectiveDevice) }"
          @click.stop="design && emit('select', field.key)"
          @dragover="design && onDragOver($event, fieldIndex)"
          @dragleave="design && (dropIdx = null)"
          @drop="design && onDrop($event, fieldIndex)"
        >
          <span
            v-if="design"
            class="fr-handle"
            draggable="true"
            :title="t('oa.design.dragSortTip')"
            @dragstart="onHandleDragStart($event, field.key)"
            @dragend="dropIdx = null"
          >
            <el-icon><Rank /></el-icon>
          </span>
          <div v-if="design && selectedKey === field.key" class="fr-actions" @click.stop>
            <el-button size="small" circle :icon="Top" :aria-label="t('common.action.moveUp')" @click="emit('move', field.key, -1)" />
            <el-button size="small" circle :icon="Bottom" :aria-label="t('common.action.moveDown')" @click="emit('move', field.key, 1)" />
            <el-button size="small" circle :icon="CopyDocument" :aria-label="t('common.action.copy')" @click="emit('duplicate', field.key)" />
            <el-button size="small" circle type="danger" plain :icon="Delete" :aria-label="t('common.action.delete')" @click="emit('remove', field.key)" />
          </div>

          <el-divider v-if="field.type === 'divider'" content-position="left" class="fr-divider">{{ field.label }}</el-divider>
          <div v-else-if="field.type === 'text_block'" class="fr-text-block">{{ field.props?.content || field.description || field.label }}</div>
          <h3 v-else-if="field.type === 'section_title'" class="fr-subtitle">{{ field.label }}</h3>
          <el-form-item v-else :label="field.label" :prop="field.key" :required="requiredOf(field)">
            <LeaveCalendarField v-if="field.type === 'leave_calendar'" :field="field" />
            <DetailField
              v-else-if="field.type === 'table'"
              :field="field"
              :fields="fields"
              :form-data="modelValue"
              :model-value="modelValue[field.key]"
              :disabled="design || disabled || readonlyOf(field)"
              @update:model-value="setVal(field.key, $event)"
            />
            <OaControl
              v-else
              :field="field"
              :fields="fields"
              :model-value="modelValue[field.key]"
              :form-data="modelValue"
              :disabled="design || disabled || readonlyOf(field)"
              @update:model-value="setVal(field.key, $event)"
              @pick="onResourcePick(field, $event)"
              @apply-data="applyData"
            />
            <div v-if="field.description" class="fr-desc">{{ field.description }}</div>
          </el-form-item>
        </div>
        <div
          v-if="design"
          class="fr-tail"
          :class="{ 'fr-drop': dropIdx === group.fields.length }"
          @dragover="onDragOver($event, group.fields.length)"
          @dragleave="dropIdx = null"
          @drop="onDrop($event, group.fields.length)"
        />
      </div>
    </section>
  </el-form>
</template>

<style scoped>
.fr-form,
.fr-section-fields {
  display: flex;
  flex-wrap: wrap;
  column-gap: var(--bs-space-4);
}

.fr-form {
  display: block;
}

.fr-section {
  margin-bottom: var(--bs-space-3);
}

.fr-section-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  padding: var(--bs-space-2) 0;
  border: 0;
  border-bottom: 1px solid var(--bs-color-border-subtle);
  background: transparent;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-md);
  font-weight: 600;
  cursor: pointer;
  text-align: left;
}

.fr-item {
  position: relative;
  flex: 0 0 100%;
  min-width: 0;
}

.fr-divider {
  margin: var(--bs-space-2) 0 var(--bs-space-4);
}

.fr-text-block {
  padding: var(--bs-space-2) 0 var(--bs-space-3);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
  line-height: 1.6;
  white-space: pre-wrap;
}

.fr-subtitle {
  margin: var(--bs-space-2) 0;
  font-size: var(--bs-typography-font-size-md);
}

.fr-desc {
  width: 100%;
  margin-top: 2px;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  line-height: 1.4;
}

.fr-design {
  border: 1px dashed transparent;
  border-radius: var(--bs-radius-md);
  padding: 2px var(--bs-space-2) 2px var(--bs-space-6, 24px);
  cursor: pointer;
}

.fr-design :deep(.el-form-item__content) {
  pointer-events: none;
}

.fr-design:hover,
.fr-design.fr-active {
  border-color: var(--bs-color-brand-primary);
}

.fr-design.fr-active {
  background: var(--bs-color-brand-primary-soft);
}

.fr-design.fr-drop {
  border-color: var(--bs-color-brand-primary);
  box-shadow: inset 0 2px 0 var(--bs-color-brand-primary);
}

.fr-handle {
  position: absolute;
  left: 4px;
  top: 10px;
  display: inline-flex;
  color: var(--bs-color-fg-muted);
  cursor: grab;
}

.fr-actions {
  position: absolute;
  right: 6px;
  top: -12px;
  z-index: 2;
  display: flex;
  gap: 4px;
  padding: 2px;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-bg-elevated);
  box-shadow: var(--bs-shadow-elevation2);
}

.fr-actions .el-button + .el-button {
  margin-left: 0;
}

.fr-tail {
  flex: 0 0 100%;
  height: 14px;
}

.fr-tail.fr-drop {
  box-shadow: inset 0 2px 0 var(--bs-color-brand-primary);
}
</style>
