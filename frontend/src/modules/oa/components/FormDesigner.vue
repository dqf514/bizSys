<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, Plus, Top, Bottom } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import type { OaField, OaFieldType, OaFormSection, OaRecordSet } from '@/api/types'
import { createOaRecordSet, listOaForms, listOaRecordSets } from '@/api/oa'
import { dictTypes, listDepts, listRoles } from '@/api/admin'
import FormRenderer from './FormRenderer.vue'
import ConditionEditor from './ConditionEditor.vue'
import TableEditor from './TableEditor.vue'
import { nextFieldKey } from './fieldOps'

const props = withDefaults(defineProps<{ fields: OaField[]; sections?: OaFormSection[] }>(), {
  sections: () => [],
})
const emit = defineEmits<{
  'update:fields': [OaField[]]
  'update:sections': [OaFormSection[]]
}>()
const { t } = useI18n()
const OPTION_TYPES: OaFieldType[] = ['select', 'multi_select', 'radio', 'checkbox']
const LAYOUT_TYPES: OaFieldType[] = ['divider', 'text_block', 'section_title', 'leave_calendar']
const PALETTE: { group: string; types: OaFieldType[] }[] = [
  { group: 'common', types: ['text', 'textarea', 'number', 'phone', 'email', 'money', 'plain_amount', 'text_block', 'section_title', 'divider'] },
  { group: 'date_calc', types: ['date', 'datetime', 'time', 'daterange', 'leave_calendar', 'formula', 'serial_no'] },
  { group: 'choice_org', types: ['select', 'multi_select', 'radio', 'checkbox', 'switch', 'user', 'dept_picker', 'contact', 'record_set'] },
  { group: 'advanced_attach', types: ['file', 'image', 'smart_receipt', 'location', 'table', 'related_form'] },
  { group: 'legacy', types: ['resource', 'attendance', 'hr_ref'] },
]
const EXTRACT_KEYS = ['invoiceNo', 'totalAmount', 'taxAmount', 'currency', 'expenseCategory', 'transactionDate', 'merchantName', 'buyer']
const selectedField = ref<OaField | null>(null)
const selectedSectionId = ref('section_1')
const previewData = ref<Record<string, unknown>>({})
const device = ref<'desktop' | 'mobile'>('desktop')
const recordSets = ref<OaRecordSet[]>([])
const dictTypeOptions = ref<{ code: string; name: string }[]>([])
const relatedForms = ref<{ key: string; name: string }[]>([])
const roleScopeOptions = ref<{ code: string; name: string }[]>([])
const deptScopeOptions = ref<{ id: number; name: string }[]>([])
const recordSetVisible = ref(false)
const recordSetSaving = ref(false)
const recordSetForm = ref({ key: '', name: '', columns: 'name,amount', dataScope: 'mixed' as 'mixed' | 'company' | 'personal' })
const sectionList = computed<OaFormSection[]>(() =>
  props.sections.length ? props.sections : [{ id: 'section_1', title: t('oa.design.defaultSection'), collapsed: false }],
)
const fieldsBySection = computed(() => Object.fromEntries(sectionList.value.map((section) => [
  section.id,
  props.fields.filter((field) => (field.sectionId || sectionList.value[0]?.id) === section.id),
])))
const dataFields = computed(() => props.fields.filter((field) => !LAYOUT_TYPES.includes(field.type)))
const numericFields = computed(() => dataFields.value.filter((field) => ['number', 'money', 'plain_amount'].includes(field.type)))
const detailFields = computed(() => dataFields.value.filter((field) => field.type === 'table'))
const attachmentFields = computed(() => dataFields.value.filter((field) => ['file', 'image'].includes(field.type)))
const isLayout = computed(() => selectedField.value != null && LAYOUT_TYPES.includes(selectedField.value.type))
const selectedRecordColumns = computed(() => {
  const code = String(selectedField.value?.props?.recordSetCode ?? '')
  return recordSets.value.find((set) => set.key === code)?.columns ?? []
})
const selectedRecognition = computed(() => {
  const field = selectedField.value
  if (!field?.props) return { enabled: true, mappings: [] as Record<string, unknown>[] }
  if (!field.props.recognition) {
    field.props.recognition = { enabled: true, fillMode: 'detail_row', targetDetailKey: '', mappings: [] }
  }
  return field.props.recognition as { enabled: boolean; mappings: Record<string, unknown>[]; targetDetailKey?: string; attachToFieldKey?: string }
})

onMounted(async () => {
  const [sets, dicts, forms, roles, depts] = await Promise.allSettled([
    listOaRecordSets(),
    dictTypes(),
    listOaForms(),
    listRoles({ page: 1, size: 100 }),
    listDepts(),
  ])
  if (sets.status === 'fulfilled') recordSets.value = sets.value
  if (dicts.status === 'fulfilled') dictTypeOptions.value = dicts.value.map((item) => ({ code: item.code, name: item.name }))
  if (forms.status === 'fulfilled') relatedForms.value = forms.value.map((form) => ({ key: form.key, name: form.name }))
  if (roles.status === 'fulfilled') {
    roleScopeOptions.value = (roles.value?.items ?? []).map((role) => ({ code: role.code, name: role.name }))
  }
  if (depts.status === 'fulfilled') {
    const raw = depts.value
    const rows = Array.isArray(raw) ? raw : (raw?.items ?? [])
    deptScopeOptions.value = rows.map((dept) => ({ id: dept.id, name: dept.name }))
  }
})

function desktopSpan(field: OaField): number {
  return typeof field.span === 'object' && field.span ? field.span.desktop : (field.span ?? 24)
}

function mobileSpan(field: OaField): number {
  return typeof field.span === 'object' && field.span ? field.span.mobile : 24
}

function setDesktopSpan(field: OaField, value: number) {
  field.span = { desktop: value, mobile: mobileSpan(field) }
}

function setMobileSpan(field: OaField, value: number) {
  field.span = { desktop: desktopSpan(field), mobile: value }
}

function ensureField(field: OaField): OaField {
  if (!field.props) field.props = {}
  if (!field.id) field.id = `f_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
  if (!field.sectionId) field.sectionId = selectedSectionId.value
  return field
}

/** 选人字段的候选范围（角色 / 部门）：清空即删除该键 = 不限定 */
function setUserScope(field: OaField, key: 'userRole' | 'userDeptId', value: unknown) {
  const target = ensureField(field)
  if (!target.props) target.props = {}
  if (value === '' || value === null || value === undefined) delete target.props[key]
  else target.props[key] = value
}

interface SerialProps {
  prefix?: string
  suffix?: string
  datePart?: string
  seqDigits?: number
  resetCycle?: string
  pattern?: string
}

/**
 * 确保 `field.props.serial` 存在并返回它。
 *
 * `serial` 是**可选**的：存量表单（企微导入 / 早期版本建的）根本没有这个键，
 * 旧写法 `(selectedField!.props!.serial as any).prefix = $event` 在 `serial` 为
 * undefined 时直接抛 TypeError —— 打开一张老表单、改一下流水号前缀就白屏。
 */
function ensureSerial(field: OaField): SerialProps {
  const f = ensureField(field)
  const p = f.props as Record<string, unknown>
  if (!p.serial || typeof p.serial !== 'object') p.serial = {}
  return p.serial as SerialProps
}

/** 读 `props.serial`（不存在返回 undefined，供模板 `?.` + `??` 兜底） */
function serialOf(field: OaField | null | undefined): SerialProps | undefined {
  return (field?.props as Record<string, unknown> | undefined)?.serial as SerialProps | undefined
}

function defaultField(type: OaFieldType): OaField {
  const key = nextFieldKey(props.fields, type)
  const field: OaField = {
    id: `f_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
    key,
    label: t(`oa.fieldType.${type}`),
    type,
    sectionId: selectedSectionId.value,
    required: false,
    visible: true,
    printable: !['divider', 'leave_calendar'].includes(type),
    readonly: false,
    span: ['table', 'related_form', 'file', 'image', 'smart_receipt', 'record_set', 'leave_calendar'].includes(type)
      ? { desktop: 24, mobile: 24 }
      : { desktop: 12, mobile: 24 },
    props: {},
  }
  if (OPTION_TYPES.includes(type)) {
    field.options = [t('oa.design.optionDefault', { n: 1 }), t('oa.design.optionDefault', { n: 2 })]
    field.optionsSource = 'manual'
  }
  if (type === 'text_block') field.props = { content: t('oa.design.textBlockDefault') }
  if (type === 'money' || type === 'plain_amount') field.props = { precision: 2 }
  if (type === 'formula') {
    field.formula = ''
    field.readonly = true
    field.props = { precision: 2 }
  }
  if (type === 'serial_no') {
    field.readonly = true
    field.props = { serial: { prefix: '', suffix: '', seqDigits: 4, datePart: 'YYYYMMDD', separator: '-', resetCycle: 'day', scope: 'company', pattern: '' } }
  }
  if (type === 'table') {
    field.columns = [
      { key: 'item_name', label: t('oa.design.defaultDetailName'), type: 'text', required: false, props: { span: 12 } },
      { key: 'amount', label: t('oa.fieldType.money'), type: 'money', required: false, props: { span: 12, precision: 2 } },
    ]
    field.props = { columns: field.columns, showSummary: true, minRows: 0, maxRows: 50 }
  }
  if (type === 'related_form') field.props = { multiple: false }
  if (type === 'user') field.props = { multiple: false, defaultSelf: false }
  if (type === 'dept_picker') field.props = { multiple: false, defaultPrimaryDept: false }
  if (type === 'record_set') field.props = { recordSetCode: '', labelField: '', showCompanyRecords: true, showPersonalRecords: true }
  if (type === 'smart_receipt') field.props = { accept: 'image/jpeg,image/png,image/webp,image/gif,.pdf', maxCount: 20, recognition: { enabled: true, fillMode: 'detail_row', targetDetailKey: '', mappings: [] } }
  if (type === 'leave_calendar') field.props = { formKeys: ['auto'], periodFieldKeys: ['leave_period', 'daterange'], leaveTypeFieldKey: 'leave_type', includeRunning: false, showReason: false, height: 520 }
  if (type === 'file' || type === 'image') field.props = { allowMultiple: true, maxCount: 20 }
  return field
}

function addField(type: OaFieldType, sectionId = selectedSectionId.value, index?: number) {
  selectedSectionId.value = sectionId
  const field = defaultField(type)
  field.sectionId = sectionId
  const next = [...props.fields]
  const sectionFields = next.filter((item) => item.sectionId === sectionId)
  const anchor = index === undefined ? undefined : next.indexOf(sectionFields[index]!)
  next.splice(anchor === undefined || anchor < 0 ? next.length : anchor, 0, field)
  selectedField.value = field
  emit('update:fields', next)
}

function removeField(field: OaField) {
  emit('update:fields', props.fields.filter((item) => item !== field))
  if (selectedField.value === field) selectedField.value = null
}

function duplicateField(field: OaField) {
  const copy = JSON.parse(JSON.stringify(field)) as OaField
  copy.id = `f_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`
  copy.key = nextFieldKey(props.fields, field.type)
  const index = props.fields.indexOf(field)
  const next = [...props.fields]
  next.splice(index + 1, 0, copy)
  selectedField.value = copy
  emit('update:fields', next)
}

function moveField(field: OaField, direction: -1 | 1) {
  const siblings = props.fields.filter((item) => item.sectionId === field.sectionId)
  const index = siblings.indexOf(field)
  const target = siblings[index + direction]
  if (!target) return
  const next = [...props.fields]
  const a = next.indexOf(field)
  const b = next.indexOf(target)
  next[a] = target
  next[b] = field
  emit('update:fields', next)
}

function onDropAt(sectionId: string, index: number, raw: string) {
  try {
    const data = JSON.parse(raw) as { kind: string; key?: string; fieldType?: OaFieldType }
    if (data.kind === 'palette' && data.fieldType) {
      addField(data.fieldType, sectionId, index)
      return
    }
    if (data.kind !== 'move' || !data.key) return
    const field = props.fields.find((item) => item.key === data.key)
    if (!field) return
    const next = props.fields.filter((item) => item !== field)
    field.sectionId = sectionId
    const siblings = next.filter((item) => item.sectionId === sectionId)
    const anchor = siblings[index] ?? siblings[siblings.length - 1]
    const insertAt = anchor ? next.indexOf(anchor) + (siblings[index] ? 0 : 1) : next.length
    next.splice(insertAt, 0, field)
    selectedField.value = field
    selectedSectionId.value = sectionId
    emit('update:fields', next)
  } catch {
    return
  }
}

function onPaletteDragStart(event: DragEvent, type: OaFieldType) {
  event.dataTransfer?.setData('application/x-oa-field', JSON.stringify({ kind: 'palette', fieldType: type }))
  if (event.dataTransfer) event.dataTransfer.effectAllowed = 'copy'
}

function addSection() {
  const id = `section_${Date.now()}`
  const section: OaFormSection = { id, title: t('oa.design.newSection'), collapsed: false }
  emit('update:sections', [...sectionList.value, section])
  selectedSectionId.value = id
  selectedField.value = null
}

function patchSection(section: OaFormSection, patch: Partial<OaFormSection>) {
  emit('update:sections', sectionList.value.map((item) => (item.id === section.id ? { ...item, ...patch } : item)))
}

async function removeSection(section: OaFormSection) {
  if (sectionList.value.length <= 1) return
  try {
    await ElMessageBox.confirm(t('oa.design.deleteSectionConfirm', { name: section.title }), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  emit('update:sections', sectionList.value.filter((item) => item.id !== section.id))
  emit('update:fields', props.fields.filter((field) => field.sectionId !== section.id))
  selectedSectionId.value = sectionList.value.find((item) => item.id !== section.id)?.id ?? 'section_1'
  selectedField.value = null
}

function addOption(field: OaField) {
  field.options = [...(field.options ?? []), t('oa.design.optionDefault', { n: (field.options?.length ?? 0) + 1 })]
}

function moveOption(field: OaField, index: number, direction: -1 | 1) {
  const options = field.options ?? []
  const target = index + direction
  if (target < 0 || target >= options.length) return
  const [option] = options.splice(index, 1)
  options.splice(target, 0, option!)
}

/** 联动规则数组（带守卫）。props.linkage / linkage.rules 可能是脏数据（导入的表单、后端字段改名），
 *  直接 `.splice()` 会在非数组上抛 TypeError。 */
type LinkageRule = Record<string, unknown>

function linkageRules(field: OaField | null | undefined): LinkageRule[] {
  const linkage = field?.props?.linkage as { rules?: unknown } | undefined
  return Array.isArray(linkage?.rules) ? (linkage.rules as LinkageRule[]) : []
}

function removeLinkageRule(field: OaField, index: number) {
  const rules = linkageRules(field)
  if (index < 0 || index >= rules.length) return
  rules.splice(index, 1)
}

function addLinkageRule(field: OaField) {
  ensureField(field)
  const linkage = (field.props!.linkage ?? {}) as { rules?: unknown }
  const rules = Array.isArray(linkage.rules) ? (linkage.rules as LinkageRule[]) : []
  rules.push({ optionValue: field.options?.[0] ?? (field.type === 'switch' ? '1' : ''), showFieldIds: [], showSectionIds: [] })
  field.props!.linkage = { ...linkage, rules }
}

function addReceiptMapping() {
  selectedRecognition.value.mappings.push({ extractKey: 'totalAmount', targetKey: '', targetScope: 'detail' })
}

async function createRecordSet() {
  recordSetSaving.value = true
  try {
    const columns = recordSetForm.value.columns.split(/[,，]/).map((item) => item.trim()).filter(Boolean).map((item) => ({ key: item, label: item, span: 12 })) // scan-literal-ignore：正则里的全角字符是输入分隔符/运算符，不是界面文案
    const created = await createOaRecordSet({ ...recordSetForm.value, columns, status: 'enabled' })
    recordSets.value = await listOaRecordSets()
    if (selectedField.value?.props) selectedField.value.props.recordSetCode = created.key
    recordSetVisible.value = false
    ElMessage.success(t('common.message.saveSuccess'))
  } finally {
    recordSetSaving.value = false
  }
}
</script>

<template>
  <div class="oa-form-designer">
    <aside class="ofd-palette">
      <div class="ofd-panel-title">{{ t('oa.design.palette') }}</div>
      <div class="ofd-panel-tip">{{ t('oa.design.paletteHint') }}</div>
      <div class="ofd-palette-scroll">
        <section v-for="group in PALETTE" :key="group.group">
          <div class="palette-group-title">{{ t(`oa.design.paletteGroup.${group.group}`) }}</div>
          <div class="palette-grid">
            <button
              v-for="type in group.types"
              :key="type"
              type="button"
              class="palette-tile"
              draggable="true"
              @click="addField(type)"
              @dragstart="onPaletteDragStart($event, type)"
            >
              <span class="palette-tile-icon">{{ t(`oa.fieldType.${type}`).slice(0, 1) }}</span>
              <span>{{ t(`oa.fieldType.${type}`) }}</span>
            </button>
          </div>
        </section>
      </div>
      <el-button :icon="Plus" @click="addSection">{{ t('oa.design.addSection') }}</el-button>
    </aside>

    <main class="ofd-canvas">
      <div class="ofd-canvas-toolbar">
        <span class="ofd-panel-title">{{ t('oa.design.canvasTitle') }}</span>
        <el-radio-group v-model="device" size="small">
          <el-radio-button value="desktop">{{ t('oa.design.desktop') }}</el-radio-button>
          <el-radio-button value="mobile">{{ t('oa.design.mobile') }}</el-radio-button>
        </el-radio-group>
      </div>
      <div class="ofd-canvas-scroll" :class="{ 'is-mobile': device === 'mobile' }">
        <section
          v-for="section in sectionList"
          :key="section.id"
          class="canvas-section"
          :class="{ active: selectedSectionId === section.id && !selectedField }"
          @click="selectedSectionId = section.id; selectedField = null"
        >
          <div class="canvas-section-head">
            <el-input
              :model-value="section.title"
              size="small"
              :placeholder="t('oa.design.defaultSection')"
              @click.stop
              @update:model-value="patchSection(section, { title: String($event) })"
            />
            <el-popconfirm :title="t('oa.design.deleteSectionConfirm', { name: section.title })" @confirm="removeSection(section)">
              <template #reference>
                <el-button size="small" type="danger" plain :icon="Delete" :disabled="sectionList.length <= 1" :aria-label="t('common.action.delete')" @click.stop />
              </template>
            </el-popconfirm>
          </div>
          <FormRenderer
            :fields="fieldsBySection[section.id] ?? []"
            :sections="[{ ...section, title: '' }]"
            v-model="previewData"
            :device="device"
            design
            :selected-key="selectedField?.key"
            @select="selectedField = props.fields.find((field) => field.key === $event) ?? null; selectedSectionId = section.id"
            @move="(key, direction) => moveField(props.fields.find((field) => field.key === key)!, direction)"
            @remove="removeField(props.fields.find((field) => field.key === $event)!)"
            @duplicate="duplicateField(props.fields.find((field) => field.key === $event)!)"
            @drop-at="(index, raw) => onDropAt(section.id, index, raw)"
          />
          <el-empty v-if="!(fieldsBySection[section.id] ?? []).length" :description="t('oa.design.canvasEmpty')" :image-size="48" />
        </section>
      </div>
    </main>

    <aside class="ofd-props">
      <div class="ofd-props-head">
        <span class="ofd-panel-title">{{ t('oa.design.props') }}</span>
        <el-button v-if="selectedField" size="small" type="danger" plain :icon="Delete" @click="removeField(selectedField)">
          {{ t('oa.design.deleteField') }}
        </el-button>
      </div>
      <div v-if="selectedField" class="ofd-props-scroll">
        <el-form label-position="top" size="small">
          <el-form-item :label="t('oa.design.fieldLabel')"><el-input v-model="selectedField.label" /></el-form-item>
          <el-form-item v-if="!isLayout" :label="t('oa.design.fieldKey')"><el-input v-model="selectedField.key" /></el-form-item>
          <el-form-item :label="t('oa.design.fieldType')"><el-input :model-value="t(`oa.fieldType.${selectedField.type}`)" disabled /></el-form-item>
          <div class="props-switches">
            <el-form-item v-if="!isLayout" :label="t('oa.design.required')"><el-switch v-model="selectedField.required" /></el-form-item>
            <el-form-item :label="t('oa.design.visible')"><el-switch v-model="selectedField.visible" /></el-form-item>
            <el-form-item :label="t('oa.design.printable')"><el-switch v-model="selectedField.printable" /></el-form-item>
          </div>
          <el-form-item v-if="!isLayout" :label="t('oa.design.placeholder')"><el-input v-model="selectedField.placeholder" /></el-form-item>
          <el-form-item :label="t('oa.design.fieldDescription')"><el-input v-model="selectedField.description" /></el-form-item>
          <el-form-item v-if="selectedField.type === 'text_block'" :label="t('oa.design.textContent')">
            <el-input :model-value="String(selectedField.props?.content ?? '')" type="textarea" :rows="4" @update:model-value="ensureField(selectedField!).props!.content = $event" />
          </el-form-item>
          <div class="props-section-title">{{ t('oa.design.gridLayout') }}</div>
          <div class="span-grid">
            <el-form-item :label="t('oa.design.desktopSpan')">
              <div class="span-control">
                <el-input-number
                  :model-value="desktopSpan(selectedField)"
                  :min="6"
                  :max="24"
                  :step="2"
                  controls-position="right"
                  :aria-label="t('oa.design.desktopSpan')"
                  @update:model-value="setDesktopSpan(selectedField, Number($event ?? 24))"
                />
                <el-radio-group
                  :model-value="desktopSpan(selectedField)"
                  size="small"
                  :aria-label="t('oa.design.desktopSpan')"
                  @update:model-value="setDesktopSpan(selectedField, Number($event))"
                >
                  <el-radio-button :value="6">1/4</el-radio-button>
                  <el-radio-button :value="12">1/2</el-radio-button>
                  <el-radio-button :value="24">{{ t('oa.design.fullRow') }}</el-radio-button>
                </el-radio-group>
              </div>
            </el-form-item>
            <el-form-item :label="t('oa.design.mobileSpan')">
              <div class="span-control">
                <el-input-number
                  :model-value="mobileSpan(selectedField)"
                  :min="12"
                  :max="24"
                  :step="12"
                  controls-position="right"
                  :aria-label="t('oa.design.mobileSpan')"
                  @update:model-value="setMobileSpan(selectedField, Number($event ?? 24))"
                />
                <el-radio-group
                  :model-value="mobileSpan(selectedField)"
                  size="small"
                  :aria-label="t('oa.design.mobileSpan')"
                  @update:model-value="setMobileSpan(selectedField, Number($event))"
                >
                  <el-radio-button :value="12">1/2</el-radio-button>
                  <el-radio-button :value="24">{{ t('oa.design.fullRow') }}</el-radio-button>
                </el-radio-group>
              </div>
            </el-form-item>
          </div>
          <div class="prop-tip grid-tip">{{ t('oa.design.gridLayoutTip') }}</div>
          <el-form-item v-if="['text', 'textarea', 'location'].includes(selectedField.type)" :label="t('oa.design.maxlength')">
            <el-input-number v-model="selectedField.maxlength" :min="1" :max="5000" />
          </el-form-item>
          <el-form-item v-if="['number', 'money', 'plain_amount', 'formula'].includes(selectedField.type)" :label="t('oa.design.precision')">
            <el-input-number :model-value="Number(selectedField.props?.precision ?? 2)" :min="0" :max="8" @update:model-value="ensureField(selectedField!).props!.precision = $event" />
          </el-form-item>
          <el-form-item v-if="!isLayout" :label="t('oa.design.exposeVariable')">
            <el-switch v-model="selectedField.exposeVariable" />
            <div class="prop-tip">{{ t('oa.design.exposeTip') }}</div>
          </el-form-item>

          <template v-if="OPTION_TYPES.includes(selectedField.type)">
            <el-form-item :label="t('oa.design.optionsSource')">
              <el-radio-group v-model="selectedField.optionsSource">
                <el-radio-button value="manual">{{ t('oa.design.optionsSourceManual') }}</el-radio-button>
                <el-radio-button value="dict">{{ t('oa.design.optionsSourceDict') }}</el-radio-button>
                <el-radio-button value="option_set">{{ t('oa.design.optionsSourceRecordSet') }}</el-radio-button>
              </el-radio-group>
            </el-form-item>
            <el-form-item v-if="selectedField.optionsSource === 'dict'" :label="t('oa.design.dictType')">
              <el-select v-model="selectedField.dictType" filterable allow-create default-first-option>
                <el-option v-for="item in dictTypeOptions" :key="item.code" :value="item.code" :label="`${item.name} (${item.code})`" />
              </el-select>
            </el-form-item>
            <el-form-item v-else-if="selectedField.optionsSource === 'option_set'" :label="t('oa.design.recordSet')">
              <el-select :model-value="String(selectedField.props?.optionSetCode ?? '')" filterable @update:model-value="ensureField(selectedField!).props!.optionSetCode = $event">
                <el-option v-for="set in recordSets" :key="set.key" :value="set.key" :label="set.name" />
              </el-select>
            </el-form-item>
            <el-form-item v-else :label="t('oa.design.options')">
              <div class="options-editor">
                <div v-for="(_, index) in selectedField.options" :key="index" class="option-row">
                  <el-input v-model="selectedField.options![index]" />
                  <el-button :icon="Top" circle :disabled="index === 0" :aria-label="t('common.action.moveUp')" @click="moveOption(selectedField, index, -1)" />
                  <el-button :icon="Bottom" circle :disabled="index >= selectedField.options!.length - 1" :aria-label="t('common.action.moveDown')" @click="moveOption(selectedField, index, 1)" />
                  <el-button :icon="Delete" circle type="danger" plain :aria-label="t('common.action.delete')" @click="selectedField!.options!.splice(index, 1)" />
                </div>
                <el-button :icon="Plus" @click="addOption(selectedField)">{{ t('oa.design.optionAdd') }}</el-button>
              </div>
            </el-form-item>
          </template>

          <template v-if="['select', 'multi_select', 'radio', 'checkbox', 'switch'].includes(selectedField.type)">
            <el-form-item :label="t('oa.design.linkage')">
              <div class="linkage-editor">
                <div v-for="(rule, index) in linkageRules(selectedField)" :key="index" class="linkage-rule">
                  <el-select v-model="rule.optionValue" :placeholder="t('oa.design.linkageOption')">
                    <el-option v-if="selectedField.type === 'switch'" :label="t('oa.form.switchOn')" value="1" />
                    <el-option v-if="selectedField.type === 'switch'" :label="t('oa.form.switchOff')" value="0" />
                    <el-option v-for="option in selectedField.options" v-else :key="option" :value="option" :label="option" />
                  </el-select>
                  <el-select v-model="rule.showFieldIds" multiple collapse-tags :placeholder="t('oa.design.linkageFields')">
                    <el-option v-for="field in dataFields.filter((item) => item !== selectedField)" :key="field.id || field.key" :value="field.id || field.key" :label="field.label" />
                  </el-select>
                  <el-select v-model="rule.showSectionIds" multiple collapse-tags :placeholder="t('oa.design.linkageSections')">
                    <el-option v-for="section in sectionList" :key="section.id" :value="section.id" :label="section.title" />
                  </el-select>
                  <el-button type="danger" link :icon="Delete" :aria-label="t('common.action.delete')" @click="removeLinkageRule(selectedField!, index)" />
                </div>
                <el-button :icon="Plus" @click="addLinkageRule(selectedField)">{{ t('oa.design.linkageAdd') }}</el-button>
              </div>
            </el-form-item>
          </template>

          <template v-if="selectedField.type === 'user' || selectedField.type === 'dept_picker'">
            <el-form-item :label="t('oa.design.multiple')"><el-switch :model-value="Boolean(selectedField.props?.multiple)" @update:model-value="ensureField(selectedField!).props!.multiple = $event" /></el-form-item>
            <el-form-item v-if="selectedField.type === 'user'" :label="t('oa.design.defaultSelf')"><el-switch :model-value="Boolean(selectedField.props?.defaultSelf)" @update:model-value="ensureField(selectedField!).props!.defaultSelf = $event" /></el-form-item>
            <el-form-item v-else :label="t('oa.design.defaultPrimaryDept')"><el-switch :model-value="Boolean(selectedField.props?.defaultPrimaryDept)" @update:model-value="ensureField(selectedField!).props!.defaultPrimaryDept = $event" /></el-form-item>
            <template v-if="selectedField.type === 'user'">
              <el-form-item :label="t('oa.design.userScopeRole')">
                <el-select
                  :model-value="String(selectedField.props?.userRole ?? '')"
                  clearable
                  filterable
                  :placeholder="t('oa.design.userScopeAll')"
                  @update:model-value="setUserScope(selectedField!, 'userRole', $event)"
                >
                  <el-option v-for="r in roleScopeOptions" :key="r.code" :label="r.name" :value="r.code" />
                </el-select>
              </el-form-item>
              <el-form-item :label="t('oa.design.userScopeDept')">
                <el-select
                  :model-value="selectedField.props?.userDeptId ?? null"
                  clearable
                  filterable
                  :placeholder="t('oa.design.userScopeAll')"
                  @update:model-value="setUserScope(selectedField!, 'userDeptId', $event)"
                >
                  <el-option v-for="d in deptScopeOptions" :key="d.id" :label="d.name" :value="d.id" />
                </el-select>
              </el-form-item>
              <div class="prop-tip">{{ t('oa.design.userScopeTip') }}</div>
            </template>
          </template>

          <template v-if="selectedField.type === 'daterange'">
            <el-form-item :label="t('oa.design.halfDay')"><el-switch :model-value="Boolean(selectedField.props?.halfDay)" @update:model-value="ensureField(selectedField!).props!.halfDay = $event" /></el-form-item>
            <el-form-item :label="t('oa.design.countWorkdays')"><el-switch :model-value="Boolean(selectedField.props?.countWorkdays)" @update:model-value="ensureField(selectedField!).props!.countWorkdays = $event" /></el-form-item>
            <el-form-item :label="t('oa.design.autoDaysKey')">
              <el-select :model-value="String(selectedField.props?.autoDaysKey ?? '')" clearable @update:model-value="ensureField(selectedField!).props!.autoDaysKey = $event">
                <el-option v-for="field in numericFields.filter((item) => item.type === 'number' && item !== selectedField)" :key="field.key" :value="field.key" :label="field.label" />
              </el-select>
            </el-form-item>
          </template>

          <template v-if="selectedField.type === 'file' || selectedField.type === 'image'">
            <el-form-item :label="t('oa.design.allowMultiple')">
              <el-switch :model-value="selectedField.props?.allowMultiple !== false" @update:model-value="ensureField(selectedField!).props!.allowMultiple = $event; ensureField(selectedField!).props!.maxCount = $event ? 20 : 1" />
            </el-form-item>
            <el-form-item v-if="selectedField.props?.allowMultiple !== false" :label="t('oa.design.maxCount')">
              <el-input-number :model-value="Number(selectedField.props?.maxCount ?? 20)" :min="2" :max="20" @update:model-value="ensureField(selectedField!).props!.maxCount = $event" />
            </el-form-item>
            <el-form-item :label="t('oa.design.accept')"><el-input :model-value="String(selectedField.props?.accept ?? '')" @update:model-value="ensureField(selectedField!).props!.accept = $event" /></el-form-item>
          </template>

          <template v-if="selectedField.type === 'table'">
            <el-form-item :label="t('oa.design.tableColumns')">
              <TableEditor mode="columns" :columns="selectedField.columns ?? []" @update:columns="selectedField!.columns = $event; ensureField(selectedField!).props!.columns = $event" />
            </el-form-item>
            <el-form-item :label="t('oa.design.showSummary')"><el-switch :model-value="selectedField.props?.showSummary !== false" @update:model-value="ensureField(selectedField!).props!.showSummary = $event" /></el-form-item>
            <el-form-item :label="t('oa.design.maxRows')"><el-input-number :model-value="Number(selectedField.props?.maxRows ?? 50)" :min="1" :max="200" @update:model-value="ensureField(selectedField!).props!.maxRows = $event" /></el-form-item>
          </template>

          <el-form-item v-if="selectedField.type === 'formula'" :label="t('oa.design.formulaExpr')">
            <el-input v-model="selectedField.formula" type="textarea" :rows="3" :placeholder="t('oa.design.formulaExprTip')" />
            <div class="prop-tip">{{ t('oa.design.formulaSyntaxTip') }}</div>
          </el-form-item>

          <template v-if="selectedField.type === 'serial_no'">
            <el-form-item :label="t('oa.design.serialPrefix')"><el-input :model-value="String(serialOf(selectedField)?.prefix ?? '')" @update:model-value="ensureSerial(selectedField!).prefix = $event" /></el-form-item>
            <el-form-item :label="t('oa.design.serialSuffix')"><el-input :model-value="String(serialOf(selectedField)?.suffix ?? '')" @update:model-value="ensureSerial(selectedField!).suffix = $event" /></el-form-item>
            <el-form-item :label="t('oa.design.serialDatePart')">
              <el-select :model-value="String(serialOf(selectedField)?.datePart ?? 'YYYYMMDD')" @update:model-value="ensureSerial(selectedField!).datePart = $event">
                <el-option v-for="part in ['none', 'YYYY', 'YYYYMM', 'YYYYMMDD']" :key="part" :value="part" :label="t(`oa.design.serialDate.${part}`)" />
              </el-select>
            </el-form-item>
            <el-form-item :label="t('oa.design.serialDigits')"><el-input-number :model-value="Number(serialOf(selectedField)?.seqDigits ?? 4)" :min="1" :max="10" @update:model-value="ensureSerial(selectedField!).seqDigits = $event" /></el-form-item>
            <el-form-item :label="t('oa.design.serialReset')">
              <el-select :model-value="String(serialOf(selectedField)?.resetCycle ?? 'day')" @update:model-value="ensureSerial(selectedField!).resetCycle = $event">
                <el-option v-for="cycle in ['day', 'month', 'year', 'never']" :key="cycle" :value="cycle" :label="t(`oa.design.serialResetCycle.${cycle}`)" />
              </el-select>
            </el-form-item>
            <el-form-item :label="t('oa.design.serialPattern')"><el-input :model-value="String(serialOf(selectedField)?.pattern ?? '')" placeholder="R-{YYYY}{SEQ:4}" @update:model-value="ensureSerial(selectedField!).pattern = $event" /></el-form-item>
          </template>

          <template v-if="selectedField.type === 'record_set'">
            <el-form-item :label="t('oa.design.recordSet')">
              <div class="inline-actions">
                <el-select :model-value="String(selectedField.props?.recordSetCode ?? '')" filterable @update:model-value="ensureField(selectedField!).props!.recordSetCode = $event">
                  <el-option v-for="set in recordSets" :key="set.key" :value="set.key" :label="set.name" />
                </el-select>
                <el-button :icon="Plus" @click="recordSetVisible = true">{{ t('common.action.create') }}</el-button>
              </div>
            </el-form-item>
            <el-form-item :label="t('oa.design.recordLabelField')">
              <el-select :model-value="String(selectedField.props?.labelField ?? '')" clearable @update:model-value="ensureField(selectedField!).props!.labelField = $event">
                <el-option v-for="column in selectedRecordColumns" :key="column.key" :value="column.key" :label="column.label" />
              </el-select>
            </el-form-item>
            <el-form-item :label="t('oa.design.recordCompany')"><el-switch :model-value="selectedField.props?.showCompanyRecords !== false" @update:model-value="ensureField(selectedField!).props!.showCompanyRecords = $event" /></el-form-item>
            <el-form-item :label="t('oa.design.recordPersonal')"><el-switch :model-value="selectedField.props?.showPersonalRecords !== false" @update:model-value="ensureField(selectedField!).props!.showPersonalRecords = $event" /></el-form-item>
          </template>

          <template v-if="selectedField.type === 'smart_receipt'">
            <el-form-item :label="t('oa.design.receiptEnabled')"><el-switch v-model="selectedRecognition.enabled" /></el-form-item>
            <el-form-item :label="t('oa.design.receiptTarget')">
              <el-select v-model="selectedRecognition.targetDetailKey" clearable>
                <el-option v-for="field in detailFields" :key="field.key" :value="field.key" :label="field.label" />
              </el-select>
            </el-form-item>
            <el-form-item :label="t('oa.design.receiptAttach')">
              <el-select v-model="selectedRecognition.attachToFieldKey" clearable>
                <el-option v-for="field in attachmentFields" :key="field.key" :value="field.key" :label="field.label" />
              </el-select>
            </el-form-item>
            <el-form-item :label="t('oa.design.receiptMappings')">
              <div class="mapping-list">
                <div v-for="(mapping, index) in selectedRecognition.mappings" :key="index" class="mapping-row">
                  <el-select v-model="mapping.extractKey">
                    <el-option v-for="key in EXTRACT_KEYS" :key="key" :value="key" :label="t(`oa.receiptKey.${key}`)" />
                  </el-select>
                  <el-select v-model="mapping.targetKey" filterable>
                    <el-option v-for="field in dataFields" :key="field.key" :value="field.key" :label="field.label" />
                  </el-select>
                  <el-select v-model="mapping.targetScope">
                    <el-option :label="t('oa.design.receiptScopeMain')" value="main" />
                    <el-option :label="t('oa.design.receiptScopeDetail')" value="detail" />
                  </el-select>
                  <el-button type="danger" link :icon="Delete" @click="selectedRecognition.mappings.splice(index, 1)" />
                </div>
                <el-button :icon="Plus" @click="addReceiptMapping">{{ t('oa.design.mappingAdd') }}</el-button>
              </div>
            </el-form-item>
          </template>

          <template v-if="selectedField.type === 'related_form'">
            <el-form-item :label="t('oa.design.relatedForms')">
              <el-select :model-value="selectedField.relatedFormKeys ?? []" multiple filterable @update:model-value="selectedField!.relatedFormKeys = $event as string[]">
                <el-option v-for="form in relatedForms" :key="form.key" :value="form.key" :label="form.name" />
              </el-select>
            </el-form-item>
            <el-form-item :label="t('oa.design.multiple')"><el-switch :model-value="Boolean(selectedField.props?.multiple)" @update:model-value="ensureField(selectedField!).props!.multiple = $event" /></el-form-item>
          </template>

          <template v-if="selectedField.type === 'leave_calendar'">
            <el-form-item :label="t('oa.design.calendarForms')"><el-input :model-value="((selectedField.props?.formKeys as string[]) ?? []).join(',')" @update:model-value="ensureField(selectedField!).props!.formKeys = String($event).split(',').map((x) => x.trim()).filter(Boolean)" /></el-form-item>
            <el-form-item :label="t('oa.design.calendarRunning')"><el-switch :model-value="Boolean(selectedField.props?.includeRunning)" @update:model-value="ensureField(selectedField!).props!.includeRunning = $event" /></el-form-item>
            <el-form-item :label="t('oa.design.calendarReason')"><el-switch :model-value="Boolean(selectedField.props?.showReason)" @update:model-value="ensureField(selectedField!).props!.showReason = $event" /></el-form-item>
          </template>

          <template v-if="!isLayout">
            <el-form-item><ConditionEditor :model-value="selectedField.showWhen" :fields="dataFields.filter((field) => field !== selectedField)" :title="t('oa.design.condShow')" @update:model-value="selectedField!.showWhen = $event" /></el-form-item>
            <el-form-item><ConditionEditor :model-value="selectedField.requiredWhen" :fields="dataFields.filter((field) => field !== selectedField)" :title="t('oa.design.condRequired')" @update:model-value="selectedField!.requiredWhen = $event" /></el-form-item>
            <el-form-item><ConditionEditor :model-value="selectedField.readonlyWhen" :fields="dataFields.filter((field) => field !== selectedField)" :title="t('oa.design.condReadonly')" @update:model-value="selectedField!.readonlyWhen = $event" /></el-form-item>
          </template>
        </el-form>
      </div>
      <el-empty v-else :description="t('oa.design.propsEmpty')" />
    </aside>

    <el-dialog v-model="recordSetVisible" :title="t('oa.design.recordSetCreate')" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t('oa.design.formKey')" required><el-input v-model="recordSetForm.key" placeholder="expense_records" /></el-form-item>
        <el-form-item :label="t('oa.design.formName')" required><el-input v-model="recordSetForm.name" /></el-form-item>
        <el-form-item :label="t('oa.design.recordColumns')" required><el-input v-model="recordSetForm.columns" :placeholder="t('oa.design.recordColumnsTip')" /></el-form-item>
        <el-form-item :label="t('oa.design.recordScope')">
          <el-radio-group v-model="recordSetForm.dataScope">
            <el-radio-button value="mixed">{{ t('oa.design.recordScopeMixed') }}</el-radio-button>
            <el-radio-button value="company">{{ t('oa.design.recordScopeCompany') }}</el-radio-button>
            <el-radio-button value="personal">{{ t('oa.design.recordScopePersonal') }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="recordSetVisible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="recordSetSaving" @click="createRecordSet">{{ t('common.action.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.oa-form-designer {
  display: flex;
  gap: var(--bs-space-3);
  flex: 1;
  min-height: 0;
}

.ofd-palette,
.ofd-canvas,
.ofd-props {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  min-height: 0;
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-bg-surface);
  padding: var(--bs-space-3);
}

.ofd-palette {
  width: 240px;
  flex: none;
}

.ofd-canvas {
  flex: 1;
  min-width: 0;
  background: var(--bs-color-fill-lighter);
}

.ofd-props {
  width: 380px;
  flex: none;
}

.ofd-panel-title {
  color: var(--bs-color-fg-default);
  font-weight: 600;
}

.ofd-panel-tip,
.prop-tip {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.5;
}

.ofd-palette-scroll,
.ofd-canvas-scroll,
.ofd-props-scroll {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
}

.palette-group-title {
  margin: var(--bs-space-3) 0 var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.palette-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--bs-space-1);
}

.palette-tile {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--bs-space-1);
  min-height: 54px;
  padding: var(--bs-space-2) 2px;
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-xs);
  cursor: grab;
}

.palette-tile:hover {
  border-color: var(--bs-color-brand-primary);
  background: var(--bs-color-brand-primary-soft);
}

.palette-tile-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-brand-primary);
  font-weight: 600;
}

.ofd-canvas-toolbar,
.ofd-props-head,
.canvas-section-head,
.inline-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.canvas-section {
  margin-bottom: var(--bs-space-3);
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-bg-surface);
}

.canvas-section.active {
  border-color: var(--bs-color-brand-primary);
}

.canvas-section-head {
  margin-bottom: var(--bs-space-2);
}

.canvas-section-head .el-input {
  max-width: 360px;
}

.is-mobile {
  max-width: 390px;
  margin: 0 auto;
}

.props-switches {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: var(--bs-space-2);
}

.props-section-title {
  padding-top: var(--bs-space-2);
  border-top: 1px solid var(--bs-color-border-subtle);
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 600;
}

.span-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 0;
}

.span-control {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  width: 100%;
}

.span-control .el-input-number {
  width: 104px;
  flex: none;
}

.span-control .el-radio-group {
  flex: 1;
  min-width: 0;
}

.span-control .el-radio-button {
  flex: 1;
}

.span-control :deep(.el-radio-button__inner) {
  width: 100%;
  padding-inline: var(--bs-space-2);
}

.grid-tip {
  margin: calc(-1 * var(--bs-space-2)) 0 var(--bs-space-3);
}

.options-editor,
.linkage-editor,
.mapping-list {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--bs-space-2);
  width: 100%;
}

.option-row,
.linkage-rule,
.mapping-row {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  width: 100%;
}

.option-row .el-input,
.linkage-rule .el-select,
.mapping-row .el-select {
  flex: 1;
  min-width: 0;
}

.linkage-rule {
  flex-wrap: wrap;
  padding: var(--bs-space-2);
  border: 1px dashed var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
}

.option-row .el-button + .el-button,
.mapping-row .el-button + .el-button {
  margin-left: 0;
}

.inline-actions .el-select {
  flex: 1;
}

@media (max-width: 1280px) {
  .oa-form-designer {
    overflow-x: auto;
  }

  .ofd-palette {
    width: 210px;
  }

  .ofd-canvas {
    min-width: 480px;
  }

  .ofd-props {
    width: 340px;
  }
}
</style>
