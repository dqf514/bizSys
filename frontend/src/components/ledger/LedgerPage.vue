<script setup lang="ts">
/**
 * 单据台账通用页（模型中心 0.36.0）。
 *
 * 11 类单据（数模资产 / 刀路 / 扫描比对 / 油泥批次 / 油泥材料 / 工单 / 变更 / 增材 / 涂装 /
 * 齐套 / 外协）的后端是同一套九件套（`modelcenter/ledger.py`），所以前端也只写**一个**页面：
 *
 * - 状态页签由 `GET …/meta` 的 `states` 派生（计数走 `…/counts`，`all` 永远最左）；
 * - 新建 / 编辑 / 详情共用一个弹窗，**表单控件由 `/meta` 的字段规格生成**（text / textarea /
 *   number / int / date / select / soft_ref），文案优先走 i18n `<ns>.field.<列名>`；
 * - 状态流转交给 `TransitionBar`（按钮由 `GET …/{id}/transitions` 下发，前端不判断权限）；
 * - 锁定态（冻结 / 已完工 / 已批准 …）只允许详情 + 流转，**编辑 / 删除按钮直接不渲染**；
 * - 走审批引擎的单据（工程变更）页脚是「保存草稿 + 提交审批」两个按钮。
 *
 * 页面只声明差异：`columns` / `lockedStates` / `systemFields` / `searchFields` / 行内额外动作。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import DangerZone from '@/components/common/DangerZone.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import TransitionBar from '@/components/flow/TransitionBar.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import { fetchRefOptions, hasRefOptions } from './refOptions'
import { fetchRelated, type RelatedGroup } from './related'
import { statusTag, toCamel, toSnake } from './util'
import type { ListColumn } from '@/components/list/types'
import { useListPage } from '@/composables/useListPage'
import { useFlowCapability } from '@/composables/useFlowCapability'
import { useIsMobile } from '@/composables/useIsMobile'
import { useAuthStore } from '@/stores/auth'
import type { LedgerApi } from '@/api/ledger'
import type { LedgerField, LedgerFieldKind, LedgerMeta, LedgerRow, TransitionItem } from '@/api/types'

defineOptions({ name: 'LedgerPage' })

const props = withDefaults(
  defineProps<{
    /**
     * **资源级** i18n 前缀（`digitalasset.assetFile` / `mes.workOrder` …）。
     *
     * 本仓 i18n 是「域名即根、文件里再按资源分块」，所以运行时键是
     * `<域>.<资源>.<段>`，与后端 `Edge.label_key` 完全对齐。页面用它拼
     * `title` / `create` / `edit` / `detail` / `searchLabel` / `searchPlaceholder` /
     * `submitTip` / `status.<码>` / `action.<码>` / `field.<列名>` / `option.<列名>.<码>`。
     */
    ns: string
    /** 台账客户端（`createLedgerApi` 的产物） */
    api: LedgerApi
    /** 权限码前缀（如 `mes:workOrder`） */
    permPrefix: string
    /** 表格列（camelCase prop；至少留一列 `minWidth` 弹性列） */
    columns: ListColumn[]
    /** 这些状态下禁止编辑 / 删除（与后端 `locked_states` 一致） */
    lockedStates?: string[]
    /** 单号列的 prop —— 渲染成可点链接，打开详情 */
    docNoProp?: string
    /** 后端取号 / 专用动作维护的字段：新建时隐藏、其余态只读 */
    systemFields?: string[]
    /** 仅编辑态只读（新建时仍可填，如数模的资产码 + 版本号） */
    editReadonlyFields?: string[]
    /** 额外检索字段（`key` 会进 `filters[key]`） */
    searchFields?: SearchField[]
    /** 行内额外动作（上传 / 下载 …），与详情 / 编辑 / 删除并列 */
    extraRowActions?: (row: LedgerRow) => ActionItem[]
    /** 额外动作的处理器（`key` 不属于内置三动作时调用） */
    extraActionHandler?: (key: string, row: LedgerRow) => void | Promise<void>
    /** 走审批引擎的单据：提供后页脚是「保存草稿 + 提交审批」 */
    approval?: { bizType: string; submitPerm: string }
    /** 提交审批（`POST …/submit`） */
    submitFn?: (id: number) => Promise<unknown>
    /**
     * 关联记录资源码（0.78.0，列表查看统一）：详情态经 `GET /modelcenter/related`
     * 拉取并渲染「关联记录」区；后端未登记该 kind 时自动不渲染。
     */
    relatedKind?: string
  }>(),
  {
    lockedStates: () => [],
    docNoProp: '',
    systemFields: () => [],
    editReadonlyFields: () => [],
    searchFields: () => [],
    relatedKind: '',
  },
)

const { t, te } = useI18n()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const { isMobile } = useIsMobile()
const { flowEnabled, submitFrom } = useFlowCapability()

/* ---------------- 元数据 ---------------- */

const meta = ref<LedgerMeta | null>(null)
const metaFields = computed<LedgerField[]>(() => meta.value?.fields ?? [])

/* ---------------- 列表 ---------------- */

const statusTabs = ref<StatusTabItem[]>([{ value: 'all', labelKey: 'common.action.all', count: 0 }])

const list = useListPage<LedgerRow>({
  fetch: async (params) => {
    const data = await props.api.list(params)
    void refreshCounts()
    return data
  },
  exportFn: (params) => props.api.exportList(params),
  defaultStatus: 'all',
})

async function refreshCounts() {
  if (!meta.value) return
  await list.loadCounts(() => props.api.counts(), statusTabs.value)
}

/** 状态页签由 `/meta` 派生：文案优先走 `<ns>.status.<英文码>`，缺失时回落后端标签 */
function buildTabs() {
  const states = meta.value?.states ?? []
  statusTabs.value = [
    { value: 'all', labelKey: 'common.action.all', count: 0 },
    ...states.map((s) => ({ value: s.value, label: statusLabel(s.value, s.label), count: 0 })),
  ]
}

/**
 * 深链 `?id=<行 id>`（0.43.0 工作台「我今天要做的」点工单 / 检验）：meta 加载完后拉一次
 * 详情并直接开只读弹窗。**只做加法** —— 地址栏没有 `id` 时行为与 0.36.0 完全一致，
 * 所以对全部台账页安全；查不到（已删除 / 无权限）时静默不开弹窗。
 */
async function openDeepLinkedRow() {
  const raw = route.query.id
  const id = Number(typeof raw === 'string' ? raw : Array.isArray(raw) ? raw[0] : 0)
  if (!Number.isInteger(id) || id <= 0) return
  try {
    openView(await props.api.detail(id))
  } catch {
    /* http 已提示 */
  }
}

onMounted(async () => {
  try {
    meta.value = await props.api.meta()
  } catch {
    /* http 已提示；没有 meta 就没有页签与表单 */
  }
  buildTabs()
  await refreshCounts()
  await openDeepLinkedRow()
})

/* ---------------- 文案 ---------------- */

function fieldLabel(f: LedgerField): string {
  const key = `${props.ns}.field.${f.key}`
  return te(key) ? t(key) : f.label
}

function optionLabel(col: string, code: string, fallback: string): string {
  const key = `${props.ns}.option.${col}.${code}`
  return te(key) ? t(key) : fallback
}

function statusLabel(state: string, fallback: string): string {
  const key = `${props.ns}.status.${state}`
  return te(key) ? t(key) : fallback
}

function optionsOfField(f: LedgerField): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [code, label] of Object.entries(f.options ?? {})) out[code] = optionLabel(f.key, code, label)
  return out
}

/* ---------------- 检索 ---------------- */

const searchModel = ref<Record<string, unknown>>({ q: '' })

const searchBarFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: `${props.ns}.searchLabel`,
    placeholderKey: `${props.ns}.searchPlaceholder`,
    width: 260,
  },
  ...props.searchFields,
])

function applySearch() {
  list.query.q = String(searchModel.value.q ?? '')
  const filters: Record<string, unknown> = {}
  for (const f of props.searchFields) filters[f.key] = searchModel.value[f.key] ?? ''
  list.query.filters = filters
  list.search()
}

/** 「重置」要连搜索框一起清 —— `useListPage.reset()` 只清它自己的 query */
function resetSearch() {
  const next: Record<string, unknown> = { q: '' }
  for (const f of props.searchFields) next[f.key] = ''
  searchModel.value = next
  list.reset()
}

/* ---------------- 列 ---------------- */

const columns = computed<ListColumn[]>(() => {
  const base = props.columns.map((col) => {
    if (col.labelKey) return col
    const snake = toSnake(col.prop)
    const key = `${props.ns}.field.${snake}`
    if (te(key)) return { ...col, labelKey: key }
    const f = metaFields.value.find((x) => x.key === snake)
    return { ...col, label: f?.label ?? col.label ?? col.prop }
  })
  if (base.some((c) => c.prop === 'statusText')) return base
  return [...base, { prop: 'statusText', labelKey: 'common.form.status', width: 110, sortable: 'status' }]
})

/* ---------------- 行内动作 ---------------- */

function isLocked(row: LedgerRow | null): boolean {
  return !!row && props.lockedStates.includes(String(row.status))
}

/**
 * 行操作（0.53.0 起**不含删除**）：删除是「先评估影响、再确认」的动作，
 * 放在列表行里太容易误触 —— 统一挪到详情弹窗的「危险操作」区。
 */
function rowActions(row: LedgerRow): ActionItem[] {
  const actions: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  if (!isLocked(row)) {
    actions.push({ key: 'edit', tip: 'common.action.edit', perm: `${props.permPrefix}:edit` })
  }
  return [...actions, ...(props.extraRowActions?.(row) ?? [])]
}

async function onRowSelect(key: string, row: LedgerRow) {
  if (key === 'detail') {
    openView(row)
    return
  }
  if (key === 'edit') {
    openEdit(row)
    return
  }
  await props.extraActionHandler?.(key, row)
}

/** 详情里删除成功：关弹窗 + 刷新列表 */
function onDeleted() {
  dialog.visible = false
  list.refresh()
}

/* ---------------- 弹窗（新建 / 编辑 / 详情）---------------- */

type DialogMode = 'create' | 'edit' | 'view'

const dialog = reactive({
  visible: false,
  mode: 'create' as DialogMode,
  id: 0,
  row: null as LedgerRow | null,
  saving: false,
  submitting: false,
  transitioning: false,
})

const form = reactive<Record<string, unknown>>({})
const original = ref<Record<string, unknown>>({})
const transitions = ref<TransitionItem[]>([])

/* ---------------- 关联记录（0.78.0，列表查看统一 · 后续改造④） ---------------- */

const relatedGroups = ref<RelatedGroup[]>([])

async function loadRelated(id: number) {
  relatedGroups.value = await fetchRelated(props.relatedKind, id)
}

/** 分组标题：`common.ledger.relGroup_<key>`，缺键回落 key 本身 */
function groupLabel(key: string): string {
  const k = `common.ledger.relGroup_${key}`
  return te(k) ? t(k) : key
}

function gotoRelated(link: string) {
  dialog.visible = false
  void router.push(link)
}

const visibleFields = computed(() =>
  metaFields.value.filter((f) => !(dialog.mode === 'create' && props.systemFields.includes(f.key))),
)

function isSystem(key: string): boolean {
  return props.systemFields.includes(key)
}

function fieldDisabled(f: LedgerField): boolean {
  if (dialog.mode === 'view') return true
  if (isSystem(f.key)) return true
  if (dialog.mode === 'edit' && props.editReadonlyFields.includes(f.key)) return true
  return false
}

function spanOf(f: LedgerField): number {
  return isMobile.value || f.kind === 'textarea' ? 24 : 12
}

function textValue(key: string): string {
  const v = form[key]
  return typeof v === 'string' ? v : v === undefined || v === null ? '' : String(v)
}

function numberValue(key: string): number | undefined {
  const v = form[key]
  return typeof v === 'number' ? v : undefined
}

function setValue(key: string, value: unknown): void {
  form[key] = value === undefined ? null : value
}

function fillForm(row: LedgerRow | null) {
  for (const k of Object.keys(form)) delete form[k]
  const snap: Record<string, unknown> = {}
  for (const f of metaFields.value) {
    const raw = row ? row[toCamel(f.key)] : undefined
    const v = raw === null || raw === undefined ? '' : raw
    form[f.key] = v
    snap[f.key] = v
  }
  original.value = snap
}

async function loadTransitions(id: number) {
  // 入口权限是 `require_any_perm(全部边权限 + :transition)`；连 `:transition` 都没有就静默
  const silent = !auth.hasPerm(`${props.permPrefix}:transition`)
  try {
    const data = await props.api.transitions(id, silent)
    transitions.value = data.items ?? []
  } catch {
    transitions.value = []
  }
}

async function hydrate(row: LedgerRow) {
  dialog.id = row.id
  dialog.row = row
  fillForm(row)
  // 流转后可能进入锁定态（已下发 / 已批准 …）：编辑态自动降级成只读
  if (dialog.mode === 'edit' && isLocked(row)) dialog.mode = 'view'
  // 关联记录只在详情态拉取（编辑态不显示，也不浪费请求）
  if (dialog.mode === 'view' && props.relatedKind) void loadRelated(row.id)
  else relatedGroups.value = []
  await loadTransitions(row.id)
}

function openCreate() {
  dialog.mode = 'create'
  dialog.id = 0
  dialog.row = null
  transitions.value = []
  fillForm(null)
  dialog.visible = true
}

function openEdit(row: LedgerRow) {
  dialog.mode = 'edit'
  dialog.visible = true
  void hydrate(row)
}

function openView(row: LedgerRow) {
  dialog.mode = 'view'
  dialog.visible = true
  void hydrate(row)
}

/** 插槽用：重新拉一次单据（上传 / 下载完刷新文件信息） */
async function reloadRow() {
  if (!dialog.id) return
  try {
    await hydrate(await props.api.detail(dialog.id))
    list.refresh()
  } catch {
    /* http 已提示 */
  }
}

/* ---------------- 保存 ---------------- */

function isBlank(v: unknown): boolean {
  if (v === undefined || v === null) return true
  return typeof v === 'string' && !v.trim()
}

function normalize(f: LedgerField, raw: unknown): unknown {
  if (f.kind === 'number' || f.kind === 'int') {
    const n = typeof raw === 'number' ? raw : Number(raw)
    return Number.isFinite(n) ? n : raw
  }
  return typeof raw === 'string' ? raw.trim() : raw
}

/**
 * 入参：新建只发**非空**字段（让后端默认值与自动取号生效）；
 * 编辑只发**改动过**的键（后端是合并语义）。
 *
 * **不发 `version`** —— 后端 `crud.apply_values` 对入参逐键 `setattr`，带上会把乐观锁列覆盖掉。
 */
function buildPayload(): Record<string, unknown> {
  const create = dialog.mode === 'create'
  const payload: Record<string, unknown> = {}
  for (const f of metaFields.value) {
    if (create && isSystem(f.key)) continue
    const raw = form[f.key]
    const before = original.value[f.key]
    if (create) {
      if (isBlank(raw)) continue
      payload[toCamel(f.key)] = normalize(f, raw)
      continue
    }
    const blank = isBlank(raw)
    if (blank && isBlank(before)) continue
    if (blank) {
      // 枚举不允许清空（后端要求 select 取值必须在选项里）
      if (f.kind === 'select') continue
      payload[toCamel(f.key)] = ['text', 'textarea', 'soft_ref'].includes(f.kind) ? '' : null
      continue
    }
    if (typeof raw === 'string' && typeof before === 'string' && raw.trim() === before.trim()) continue
    if (typeof raw !== 'string' && raw === before) continue
    payload[toCamel(f.key)] = normalize(f, raw)
  }
  return payload
}

function missingRequired(): LedgerField[] {
  return metaFields.value.filter((f) => {
    if (!f.required || isSystem(f.key)) return false
    return isBlank(form[f.key])
  })
}

async function save(submit = false) {
  const missing = missingRequired()
  if (missing.length) {
    ElMessage.warning(t('common.ledger.requiredMissing', { fields: missing.map(fieldLabel).join(', ') }))
    return
  }
  const isCreate = dialog.mode === 'create'
  const payload = buildPayload()
  if (!isCreate && !Object.keys(payload).length) {
    ElMessage.info(t('common.ledger.noChanges'))
    return
  }
  if (submit) dialog.submitting = true
  else dialog.saving = true
  try {
    const saved = isCreate ? await props.api.create(payload) : await props.api.update(dialog.id, payload)
    if (submit && props.submitFn) {
      await props.submitFn(saved.id)
      ElMessage.success(t('common.message.submitSuccess'))
      dialog.visible = false
    } else {
      ElMessage.success(isCreate ? t('common.message.createSuccess') : t('common.message.updateSuccess'))
      if (isCreate) dialog.visible = false
      else await hydrate(saved)
    }
    list.refresh()
  } catch {
    /* http 已提示；弹窗保持打开，让人能改 */
  } finally {
    dialog.saving = false
    dialog.submitting = false
  }
}

/* ---------------- 流转 ---------------- */

/** `apply_transition` 只 `setattr` 不转类型 —— 按字段规格把字符串强转回数字 */
function coerceValues(values: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  for (const [k, v] of Object.entries(values)) {
    const f = metaFields.value.find((x) => x.key === k)
    if (f && (f.kind === 'number' || f.kind === 'int') && typeof v === 'string') {
      const n = Number(v)
      out[k] = Number.isFinite(n) ? n : v
    } else {
      out[k] = v
    }
  }
  return out
}

async function onTransition(action: string, values: Record<string, unknown>) {
  if (!dialog.id) return
  dialog.transitioning = true
  try {
    const row = await props.api.transition(dialog.id, action, coerceValues(values))
    ElMessage.success(t('common.message.operationSuccess'))
    await hydrate(row)
    list.refresh()
  } catch {
    /* 守卫拦下时后端文案已提示；重拉一次让按钮可用态与守卫文案跟上 */
    await loadTransitions(dialog.id)
  } finally {
    dialog.transitioning = false
  }
}

const needSpecs = computed<Record<string, { kind?: LedgerFieldKind; options?: Record<string, string> }>>(() => {
  const out: Record<string, { kind?: LedgerFieldKind; options?: Record<string, string> }> = {}
  for (const f of metaFields.value) out[f.key] = { kind: f.kind, options: optionsOfField(f) }
  return out
})

const needLabels = computed<Record<string, string>>(() =>
  Object.fromEntries(metaFields.value.map((f) => [f.key, fieldLabel(f)])),
)

/* ---------------- 提交审批 ---------------- */

const submitPermCode = computed(() => props.approval?.submitPerm ?? '')

const canSubmit = computed(() => {
  if (!props.approval) return false
  if (!flowEnabled(props.approval.bizType)) return false
  if (dialog.mode === 'create') return true
  return submitFrom(props.approval.bizType).includes(String(dialog.row?.status ?? ''))
})

const dialogTitle = computed(() => {
  if (dialog.mode === 'create') return t(`${props.ns}.create`)
  if (dialog.mode === 'edit') return t(`${props.ns}.edit`)
  return t(`${props.ns}.detail`)
})

/**
 * 单号列的具名槽名（`ListTable` 按 `col.slot || col.prop` 派发）。
 *
 * 用 computed 而不是 `#[props.docNoProp || 'docNo']` —— 后者 eslint-plugin-vue 解析不了
 * （动态槽名里带 `||` 会被当成属性名的一部分）。
 */
/** 危险操作区回显的被删对象名（单号优先，其次名称） */
const dangerTitle = computed(() => {
  const row = (dialog.row ?? null) as Record<string, unknown> | null
  if (!row) return dialogTitle.value
  const docNo = props.docNoProp ? row[props.docNoProp] : ''
  return String(docNo || row.name || row.title || dialogTitle.value)
})

const docNoSlot = computed(() => props.docNoProp || 'docNo')

/**
 * 声明了 `slot` 的列：把页面侧的自定义单元格透传给 `ListTable`。
 *
 * 只有**显式写了 `slot`** 的列才转发 —— 没写的列不生成任何模板，渲染行为与 0.36.0 完全一致
 * （`ListTable` 内部对未提供的具名槽回落成纯文本）。读时状态（`statusHint` / `lifeRate`）
 * 这类要渲染成徽标 / 进度条的列才需要它。
 */
const slotColumns = computed(() =>
  props.columns.filter((c) => !!c.slot).map((c) => ({ slot: c.slot as string, prop: c.prop })),
)

/** 页面侧（行内额外动作，如数模上传 / 下载）用：刷新列表、重拉弹窗里的单据 */
defineExpose({
  refresh: () => list.refresh(),
  reloadRow,
})
</script>

<template>
  <ListPage :title="t(`${props.ns}.title`)" :loading="list.loading.value">
    <template #actions>
      <slot name="actions" />
      <span v-permission="`${props.permPrefix}:create`">
        <el-button type="primary" size="small" :disabled="!meta" @click="openCreate">
          {{ t(`${props.ns}.create`) }}
        </el-button>
      </span>
      <span v-permission="`${props.permPrefix}:export`">
        <ExportButton :export-fn="list.exportList" />
      </span>
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchBarFields"
        @search="applySearch"
        @reset="resetSearch"
      />
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(list.query.status)"
        @update:model-value="list.setStatus"
      />
    </template>

    <template #toolbar>
      <slot name="toolbar" />
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="list.items.value"
        :loading="list.loading.value"
        :total="list.total.value"
        :page="Number(list.query.page)"
        :size="Number(list.query.size)"
        row-key="id"
        @update:page="list.setPage"
        @update:size="list.setSize"
        @sort-change="list.onSortChange"
      >
        <template #[docNoSlot]="{ row }">
          <el-button v-if="props.docNoProp" link type="primary" @click="openView(row)">
            {{ row[props.docNoProp] || '-' }}
          </el-button>
        </template>
        <template #statusText="{ row }">
          <el-tag size="small" effect="light" round :type="statusTag(String(row.status))">
            {{ statusLabel(String(row.status), String(row.statusText || row.status)) }}
          </el-tag>
        </template>
        <!-- 页面侧自定义单元格（只对显式声明 `slot` 的列生效） -->
        <template v-for="c in slotColumns" :key="c.slot" #[c.slot]="{ row }">
          <slot :name="c.slot" :row="row" />
        </template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="110"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k) => onRowSelect(k, row)" />
            </template>
          </el-table-column>
        </template>
        <template #cardFooter="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(k) => onRowSelect(k, row)" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 0.73.0 起统一为右侧抽屉（全站数据列表 view 的统一形式，参照往来单位抽屉；
       居中弹窗会让 35 个台账页与全站风格脱节）。表单 / 流转 / 危险区行为不变。 -->
  <el-drawer
    v-model="dialog.visible"
    :title="dialogTitle"
    size="var(--bs-layout-drawer-lg)"
    destroy-on-close
  >
    <el-alert
      v-if="dialog.mode === 'create' && props.systemFields.length"
      :title="t('common.ledger.autoNoHint')"
      type="info"
      :closable="false"
      class="ledger-hint"
    />
    <el-alert
      v-if="props.approval && dialog.mode !== 'view'"
      :title="t(`${props.ns}.submitTip`)"
      type="info"
      :closable="false"
      class="ledger-hint"
    />

    <el-form
      :label-position="isMobile ? 'top' : 'right'"
      :label-width="isMobile ? undefined : '110px'"
    >
      <el-row :gutter="16">
        <el-col v-for="f in visibleFields" :key="f.key" :span="spanOf(f)">
          <el-form-item :label="fieldLabel(f)" :required="f.required">
            <el-select
              v-if="f.kind === 'select'"
              :model-value="textValue(f.key)"
              :disabled="fieldDisabled(f)"
              clearable
              style="width: 100%"
              @update:model-value="(v: string) => setValue(f.key, v)"
            >
              <el-option
                v-for="(label, code) in optionsOfField(f)"
                :key="code"
                :label="label"
                :value="code"
              />
            </el-select>
            <el-input-number
              v-else-if="f.kind === 'number' || f.kind === 'int'"
              :model-value="numberValue(f.key)"
              :precision="f.kind === 'int' ? 0 : undefined"
              :min="f.min ?? undefined"
              :max="f.max ?? undefined"
              :disabled="fieldDisabled(f)"
              controls-position="right"
              style="width: 100%"
              @update:model-value="(v: number | undefined) => setValue(f.key, v)"
            />
            <el-date-picker
              v-else-if="f.kind === 'date'"
              :model-value="textValue(f.key)"
              :disabled="fieldDisabled(f)"
              type="date"
              value-format="YYYY-MM-DD"
              style="width: 100%"
              @update:model-value="(v: string) => setValue(f.key, v)"
            />
            <RemoteSelect
              v-else-if="f.kind === 'ref_select' || hasRefOptions(f.ref)"
              :model-value="textValue(f.key) || null"
              :disabled="fieldDisabled(f)"
              :fetch="(q: string) => fetchRefOptions(f.ref, q)"
              @update:model-value="(v: number | string | null) => setValue(f.key, v)"
            />
            <el-input
              v-else-if="f.kind === 'textarea'"
              :model-value="textValue(f.key)"
              :disabled="fieldDisabled(f)"
              type="textarea"
              :rows="2"
              :maxlength="f.maxLen || undefined"
              @update:model-value="(v: string) => setValue(f.key, v)"
            />
            <el-input
              v-else
              :model-value="textValue(f.key)"
              :disabled="fieldDisabled(f)"
              :maxlength="f.maxLen || undefined"
              @update:model-value="(v: string) => setValue(f.key, v)"
            />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>

    <slot name="formExtra" :row="dialog.row" :mode="dialog.mode" :reload="reloadRow" />

    <div v-if="transitions.length" class="ledger-transitions">
      <div class="ledger-transitions-title">{{ t('common.ledger.transitions') }}</div>
      <TransitionBar
        :items="transitions"
        :loading="dialog.transitioning"
        :need-specs="needSpecs"
        :need-labels="needLabels"
        @select="onTransition"
      />
    </div>

    <!-- 关联记录（0.78.0，列表查看统一）：仅详情态；后端登记了 resolver 且有数据才渲染 -->
    <div v-if="dialog.mode === 'view' && relatedGroups.length" class="ledger-related">
      <div class="ledger-related-title">{{ t('common.ledger.related') }}</div>
      <div v-for="g in relatedGroups" :key="g.key" class="related-group">
        <div class="related-group-title">
          {{ groupLabel(g.key) }}
          <span class="bs-tab-count">({{ g.items.length }})</span>
        </div>
        <div v-for="(item, idx) in g.items" :key="idx" class="related-item">
          <el-button v-if="item.link" link type="primary" @click="gotoRelated(item.link as string)">
            {{ item.title }}
          </el-button>
          <span v-else class="related-item-title">{{ item.title }}</span>
          <span v-if="item.subtitle" class="related-item-sub">{{ item.subtitle }}</span>
          <StatusTag v-if="item.status" :status="item.status" :i18n-prefix="item.statusPrefix || 'common.status'" />
        </div>
      </div>
    </div>

    <template #footer>
      <div class="ledger-footer">
        <!-- 删除只在详情里，且必须先看关联影响再确认（0.53.0） -->
        <DangerZone
          v-if="dialog.mode === 'view'"
          class="ledger-danger"
          :title="dangerTitle"
          :disabled="isLocked(dialog.row)"
          :disabled-reason="t('common.ledger.locked')"
          :remove="() => props.api.remove(dialog.id)"
          :preview="() => props.api.previewRemove(dialog.id)"
          @done="onDeleted"
        />
        <span v-else />
        <div class="ledger-footer-btns">
          <el-button @click="dialog.visible = false">
            {{ dialog.mode === 'view' ? t('common.action.close') : t('common.action.cancel') }}
          </el-button>
          <template v-if="dialog.mode !== 'view'">
            <el-button
              :loading="dialog.saving"
              :disabled="dialog.submitting"
              @click="save(false)"
            >
              {{ props.approval ? t('common.action.saveDraft') : t('common.action.save') }}
            </el-button>
            <el-button
              v-if="canSubmit"
              v-permission="submitPermCode"
              type="primary"
              :loading="dialog.submitting"
              :disabled="dialog.saving"
              @click="save(true)"
            >
              {{ t('common.action.submitApproval') }}
            </el-button>
          </template>
        </div>
      </div>
    </template>
  </el-drawer>
</template>

<style scoped>
.ledger-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-3);
}

.ledger-danger {
  flex: 1;
  min-width: 0;
}

.ledger-footer-btns {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  flex: none;
}

.ledger-hint {
  margin-bottom: var(--bs-space-3);
}

.ledger-transitions {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  margin-top: var(--bs-space-2);
  padding: var(--bs-space-2) var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.ledger-transitions-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

/* ---------- 关联记录区（0.78.0）：与流转区同一视觉语言 ---------- */
.ledger-related {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-1);
  margin-top: var(--bs-space-2);
  padding: var(--bs-space-2) var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.ledger-related-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.related-group + .related-group {
  margin-top: var(--bs-space-1);
  padding-top: var(--bs-space-1);
  border-top: 1px solid var(--bs-color-border-subtle);
}

.related-group-title {
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--bs-color-fg-muted);
}

.related-item {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  padding: 2px 0;
}

.related-item-title {
  color: var(--bs-color-fg-default);
  font-weight: 600;
}

.related-item-sub {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
