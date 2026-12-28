<script setup lang="ts">
/** OA 表单设计（统一流程设计页的第二页签）：表单列表 + 全屏新建/编辑（顶部基础设置与保存/取消 + 三栏字段设计器）。
 * 字段设计器复刻 TPCworkflow FormDesigner 交互（字段面板/画布实时预览/属性编辑），数据模型保持 fields[]。
 * 设计过程防抖自动保存本地草稿（localStorage，按 userId+formKey 隔离），意外关闭后可恢复；仅防意外，
 * 不改变后端草稿/发布语义。绑定流程下拉右侧"去设计" → emit('goto-def', flowDefinitionId)。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Search } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import FormDesigner from '@/modules/oa/components/FormDesigner.vue'
import FormRenderer from '@/modules/oa/components/FormRenderer.vue'
import { useDict } from '@/composables/useDict'
import {
  clearOaFormDesignDraft,
  oaFormDesignDraftKey,
  readOaFormDesignDraft,
  writeOaFormDesignDraft,
  type OaFormDesignDraftMeta,
} from '@/composables/oaFormDesignDraft'
import { useAuthStore } from '@/stores/auth'
import { iconNames, iconRegistry } from '@/icons'
import PageHeader from '@/components/common/PageHeader.vue'
import {
  bindLatestFlow,
  createOaForm,
  deleteOaForm,
  disableOaForm,
  listOaFlowDefs,
  listOaForms,
  newOaFormVersion,
  publishOaForm,
  updateOaForm,
  type OaFormPayload,
} from '@/api/oa'
import { listDepts, listRoles } from '@/api/admin'
import UserSelect from '@/components/form/UserSelect.vue'
import type { OaField, OaFieldType, OaFlowDefOption, OaForm, OaFormScope, OaFormSection, OaPrintConfig } from '@/api/types'

defineOptions({ name: 'OaFormPanel' })

const emit = defineEmits<{ (e: 'goto-def', flowDefinitionId: number): void }>()

const { t } = useI18n()
const { options: dictOptions } = useDict()
const auth = useAuthStore()

const forms = ref<OaForm[]>([])
const flowDefs = ref<OaFlowDefOption[]>([])
const categoryOptions = ref<{ value: string; label: string }[]>([])
const loading = ref(false)
/** 本地全量列表：前端关键词过滤（name/key） */
const formKeyword = ref('')
const filteredForms = computed(() => {
  const kw = formKeyword.value.trim().toLowerCase()
  if (!kw) return forms.value
  return forms.value.filter(
    (f) => f.name?.toLowerCase().includes(kw) || f.key?.toLowerCase().includes(kw),
  )
})

async function load() {
  loading.value = true
  try {
    const [f, d] = await Promise.all([listOaForms(), listOaFlowDefs()])
    forms.value = f
    flowDefs.value = d
  } catch {
    forms.value = []
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  void load()
  void loadScopeOptions()
  try {
    categoryOptions.value = await dictOptions('oa_category')
  } catch {
    categoryOptions.value = []
  }
})

const flowNameOf = computed(() => {
  const m = new Map(flowDefs.value.map((d) => [d.id, d.name]))
  return (id: number | null) => (id ? (m.get(id) ?? `#${id}`) : '')
})

const columns: ListColumn[] = [
  { prop: 'name', labelKey: 'oa.design.formName', minWidth: 140, fixed: 'left', sortable: 'local' },
  { prop: 'key', labelKey: 'oa.design.formKey', width: 150, sortable: 'local' },
  { prop: 'category', labelKey: 'oa.design.category', width: 90, sortable: 'local' },
  { prop: 'formVersion', labelKey: 'oa.design.version', width: 70, sortable: 'local' },
  { prop: 'status', labelKey: 'oa.my.status', width: 96, sortable: 'local' },
  { prop: 'flowDefinitionId', labelKey: 'oa.design.boundFlow', minWidth: 140 },
  { prop: 'publishedAt', labelKey: 'oa.design.publishedAt', width: 165, sortable: 'local' },
]

function categoryLabel(c: string) {
  return categoryOptions.value.find((o) => o.value === c)?.label || c || '-'
}

/* ---------- 新建/编辑（全屏设计器） ---------- */
const OPTION_TYPES: OaFieldType[] = ['select', 'multi_select', 'radio', 'checkbox']
const LAYOUT_TYPES: OaFieldType[] = ['divider', 'text_block', 'section_title', 'leave_calendar']

const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const editingStatus = ref<string>('')
const editingVersion = ref<number>(0)
const openingDraft = ref(false)
const saving = ref(false)
const onlinePublishedRow = computed(() =>
  form.key ? forms.value.find((f) => f.key === form.key && f.status === 'published') ?? null : null,
)

const designerTab = ref<'form' | 'preview' | 'print'>('form')
const previewDevice = ref<'desktop' | 'mobile'>('desktop')
const previewData = ref<Record<string, unknown>>({})

const form = reactive({
  key: '',
  name: '',
  category: 'other',
  icon: 'Document',
  sort: 0,
  description: '',
  flowDefinitionId: null as number | null,
  fields: [] as OaField[],
  sections: [{ id: 'section_1', title: '', collapsed: false }] as OaFormSection[],
  print: {
    enabled: true, pageSize: 'A4', orientation: 'portrait', marginMm: 12,
    showTitle: true, showDescription: true, showInitiator: true, showPrintTime: true, showApprovalHistory: true,
  } as OaPrintConfig,
  scope: { depts: [], roles: [], users: [] } as OaFormScope,
})

/* ---------- 可见范围候选项（部门 / 角色 / 账号） ---------- */
const scopeDeptOptions = ref<{ id: number; name: string }[]>([])
const scopeRoleOptions = ref<{ code: string; name: string }[]>([])

async function loadScopeOptions() {
  try {
    const raw = await listDepts()
    const rows = Array.isArray(raw) ? raw : ((raw as { items?: unknown[] }).items ?? [])
    scopeDeptOptions.value = (rows as { id: number; name: string }[]).map((d) => ({
      id: d.id,
      name: d.name,
    }))
  } catch {
    scopeDeptOptions.value = []
  }
  try {
    const page = await listRoles({ page: 1, size: 200 })
    scopeRoleOptions.value = (page.items ?? []).map((r) => ({ code: r.code, name: r.name }))
  } catch {
    scopeRoleOptions.value = []
  }
}

/* ---------- 设计器本地草稿（防抖自动保存） ---------- */
const DRAFT_DEBOUNCE_MS = 1800
const savedAt = ref('')
let saveTimer: ReturnType<typeof setTimeout> | null = null

// 编辑态以 formKey 隔离（编辑时 key 锁定不变）；新建固定用 "new"
const draftKey = computed(() =>
  oaFormDesignDraftKey(auth.user?.id, editingId.value ? form.key : 'new'),
)

function hhmmss(d: Date) {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function snapshotMeta(): OaFormDesignDraftMeta {
  return {
    key: form.key,
    name: form.name,
    category: form.category,
    icon: form.icon,
    sort: form.sort,
    description: form.description,
    flowDefinitionId: form.flowDefinitionId,
    scope: { ...form.scope },
  }
}

function persistDraft() {
  saveTimer = null
  if (!dialogVisible.value) return
  if (writeOaFormDesignDraft(draftKey.value, { meta: snapshotMeta(), fields: form.fields, sections: form.sections, print: form.print, savedAt: Date.now() })) {
    savedAt.value = hhmmss(new Date())
  }
}

watch(
  form,
  () => {
    if (!dialogVisible.value) return
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(persistDraft, DRAFT_DEBOUNCE_MS)
  },
  { deep: true },
)

function onBeforeUnload(e: BeforeUnloadEvent) {
  if (dialogVisible.value && readOaFormDesignDraft(draftKey.value)) e.preventDefault()
}
window.addEventListener('beforeunload', onBeforeUnload)

onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', onBeforeUnload)
  if (saveTimer) {
    clearTimeout(saveTimer)
    persistDraft() /* 组件卸载前把最后一次防抖内的修改落盘 */
  }
})

/** 打开前检测本地草稿：恢复 / 丢弃 / 关闭提示（保留草稿但不恢复，下次仍会提示） */
async function promptDraftIfAny(key: string): Promise<'restored' | 'fresh'> {
  const draft = readOaFormDesignDraft(key)
  if (!draft) return 'fresh'
  try {
    await ElMessageBox.confirm(
      t('oa.design.draftFound', { time: new Date(draft.savedAt).toLocaleString() }),
      t('oa.design.draftRestoreTitle'),
      {
        type: 'warning',
        confirmButtonText: t('oa.design.draftRestore'),
        cancelButtonText: t('oa.design.draftDiscard'),
        distinguishCancelAndClose: true,
      },
    )
    Object.assign(form, draft.meta, {
      fields: draft.fields,
      sections: draft.sections ?? [{ id: 'section_1', title: '', collapsed: false }],
      print: draft.print ?? form.print,
      scope: draft.meta.scope
        ? { depts: [...(draft.meta.scope.depts ?? [])], roles: [...(draft.meta.scope.roles ?? [])], users: [...(draft.meta.scope.users ?? [])] }
        : { depts: [], roles: [], users: [] },
    })
    savedAt.value = hhmmss(new Date(draft.savedAt))
    return 'restored'
  } catch (action) {
    if (action === 'cancel') clearOaFormDesignDraft(key) /* 明确丢弃 */
    return 'fresh' /* close：保留草稿，按非草稿内容继续 */
  }
}

async function openCreate() {
  editingId.value = null
  editingStatus.value = 'new'
  editingVersion.value = 0
  savedAt.value = ''
  Object.assign(form, {
    key: '', name: '', category: 'other', icon: 'Document', sort: 0, description: '',
    flowDefinitionId: null, fields: [], sections: [{ id: 'section_1', title: '', collapsed: false }],
    print: { enabled: true, pageSize: 'A4', orientation: 'portrait', marginMm: 12, showTitle: true, showDescription: true, showInitiator: true, showPrintTime: true, showApprovalHistory: true },
    scope: { depts: [], roles: [], users: [] },
  })
  await promptDraftIfAny(oaFormDesignDraftKey(auth.user?.id, 'new'))
  dialogVisible.value = true
}

async function openEdit(row: OaForm) {
  editingId.value = row.id
  editingStatus.value = row.status
  editingVersion.value = row.formVersion || 1
  savedAt.value = ''
  Object.assign(form, {
    key: row.key,
    name: row.name,
    category: row.category,
    icon: row.icon || 'Document',
    sort: row.sort,
    description: row.description,
    flowDefinitionId: row.flowDefinitionId,
    fields: (row.fields ?? []).map((f) => ({ ...f, options: f.options ? [...f.options] : undefined })),
    // row 是表格行的 reactive 代理，structuredClone 对 Proxy 会抛 DataCloneError
    // （列表接口对无分区的旧表单会补默认 sections，必走到这里）；用 JSON 深拷贝。
    sections: row.sections?.length ? JSON.parse(JSON.stringify(row.sections)) : [{ id: 'section_1', title: '', collapsed: false }],
    print: row.print ?? { enabled: true, pageSize: 'A4', orientation: 'portrait', marginMm: 12, showTitle: true, showDescription: true, showInitiator: true, showPrintTime: true, showApprovalHistory: true },
    scope: {
      depts: [...(row.scope?.depts ?? [])],
      roles: [...(row.scope?.roles ?? [])],
      users: [...(row.scope?.users ?? [])],
    },
  })
  await promptDraftIfAny(oaFormDesignDraftKey(auth.user?.id, row.key))
  dialogVisible.value = true
}

/** 关闭前确认：有草稿时选择丢弃（确认）/保留（取消）/继续编辑（叉掉提示）；返回是否关闭 */
async function confirmDiscard(): Promise<'close' | 'stay'> {
  if (saveTimer) {
    clearTimeout(saveTimer)
    persistDraft()
  }
  if (!readOaFormDesignDraft(draftKey.value)) return 'close'
  try {
    await ElMessageBox.confirm(t('oa.design.cancelTip'), t('common.action.cancel'), {
      type: 'warning',
      confirmButtonText: t('oa.design.discardDraft'),
      cancelButtonText: t('oa.design.keepDraft'),
      distinguishCancelAndClose: true,
    })
    clearOaFormDesignDraft(draftKey.value) /* 确认 = 丢弃草稿并关闭 */
    savedAt.value = ''
    return 'close'
  } catch (action) {
    return action === 'cancel' ? 'close' : 'stay' /* cancel=保留草稿关闭；close=回到编辑 */
  }
}

/** 取消按钮 / X / ESC 统一走同一确认流 */
async function onCancelClick() {
  if ((await confirmDiscard()) === 'close') dialogVisible.value = false
}

async function beforeClose(done: () => void) {
  if ((await confirmDiscard()) === 'close') done()
}

function validateForm(): string | null {
  if (!/^[a-z][a-z0-9_]*$/.test(form.key)) return t('oa.design.formKeyTip')
  if (!form.name.trim()) return t('oa.design.formName')
  if (!form.fields.length) return t('oa.design.fields')
  const keys = new Set<string>()
  for (const f of form.fields) {
    if (!f.label.trim()) return `${t('oa.design.fieldLabel')}: ${f.key}`
    if (LAYOUT_TYPES.includes(f.type)) continue
    if (!/^[a-z][a-z0-9_]*$/.test(f.key) || keys.has(f.key)) return `${t('oa.design.fieldKey')}: ${f.key}`
    keys.add(f.key)
    // 手工选项且未配级联时才强制要求选项；字典源需 dictType
    if (
      OPTION_TYPES.includes(f.type) &&
      (f.optionsSource ?? 'manual') === 'manual' &&
      !f.options?.length &&
      !f.cascade
    ) {
      return `${t('oa.design.options')}: ${f.key}`
    }
    if (OPTION_TYPES.includes(f.type) && f.optionsSource === 'dict' && !f.dictType?.trim()) {
      return `${t('oa.design.dictType')}: ${f.key}`
    }
    if (OPTION_TYPES.includes(f.type) && f.optionsSource === 'option_set' && !f.props?.optionSetCode) {
      return `${t('oa.design.recordSet')}: ${f.key}`
    }
    if (f.type === 'record_set' && !f.props?.recordSetCode) return `${t('oa.design.recordSet')}: ${f.key}`
    if (f.type === 'resource' && !f.resource) return `${t('oa.design.resourceType')}: ${f.key}`
    if (f.type === 'table' && !f.columns?.length) return `${t('oa.design.tableColumns')}: ${f.key}`
    if (f.type === 'formula' && !f.formula?.trim()) return `${t('oa.design.formulaExpr')}: ${f.key}`
    if ((f.type === 'attendance' || f.type === 'hr_ref') && !f.refType)
      return `${t('oa.design.refType')}: ${f.key}`
  }
  return null
}

async function save(closeDialog = true): Promise<boolean> {
  const err = validateForm()
  if (err) {
    ElMessage.warning(err)
    return false
  }
  const payload: OaFormPayload = {
    key: form.key,
    name: form.name,
    category: form.category,
    icon: form.icon,
    sort: form.sort,
    description: form.description,
    flowDefinitionId: form.flowDefinitionId,
    fields: form.fields.map((f) => ({
      ...f,
      required: Boolean(f.required),
      options: OPTION_TYPES.includes(f.type) ? f.options : undefined,
      exposeVariable: Boolean(f.exposeVariable),
      optionsSource: OPTION_TYPES.includes(f.type) ? (f.optionsSource ?? 'manual') : undefined,
      columns: f.type === 'table' && f.columns?.length ? f.columns : undefined,
      formula: f.type === 'formula' ? f.formula || undefined : undefined,
    })),
    sections: form.sections,
    print: form.print,
    scope: {
      depts: form.scope.depts ?? [],
      roles: form.scope.roles ?? [],
      users: form.scope.users ?? [],
    },
  }
  saving.value = true
  try {
    if (editingId.value) await updateOaForm(editingId.value, payload)
    else await createOaForm(payload)
    if (saveTimer) clearTimeout(saveTimer)
    clearOaFormDesignDraft(draftKey.value) /* 正式保存成功后清除本地草稿 */
    savedAt.value = ''
    ElMessage.success(t('common.message.saveSuccess'))
    if (closeDialog) dialogVisible.value = false
    void load()
    return true
  } catch {
    /* http notifies */
    return false
  } finally {
    saving.value = false
  }
}

/** 已发布模板点「编辑」= 直接编辑它的新版本草稿（线上版本不停用，原样继续受理新申请） */
async function openPublishedDraft(row: OaForm) {
  if (openingDraft.value) return
  openingDraft.value = true
  try {
    const hadDraft = forms.value.some((f) => f.key === row.key && f.status === 'draft')
    const draft = await newOaFormVersion(row.id)
    await openEdit(draft)
    if (hadDraft) ElMessage.info(t('oa.design.draftReuseTip', { ver: draft.formVersion }))
    void load()
  } catch {
    /* http notifies */
  } finally {
    openingDraft.value = false
  }
}

async function saveAndPublish() {
  if (!editingId.value) return
  try {
    await ElMessageBox.confirm(
      t('oa.design.publishDraftTip', { ver: editingVersion.value }),
      t('oa.design.saveAndPublish'),
      { type: 'warning' },
    )
  } catch {
    return
  }
  const ok = await save(false)
  if (!ok || !editingId.value) return
  try {
    await publishOaForm(editingId.value)
    ElMessage.success(t('oa.design.publishDone'))
    dialogVisible.value = false
    void load()
  } catch {
    /* 已保存草稿保留，http 层提示发布失败原因 */
  }
}

/* ---------- 发布 / 停用 / 版本 / 删除 ---------- */
async function doPublish(row: OaForm) {
  try {
    await ElMessageBox.confirm(t('oa.design.publishConfirm'), t('oa.design.publish'), { type: 'warning' })
    await publishOaForm(row.id)
    ElMessage.success(t('oa.design.publishDone'))
    void load()
  } catch {
    /* cancel or http notifies */
  }
}

async function doDisable(row: OaForm) {
  try {
    await ElMessageBox.confirm(t('oa.design.disableConfirm'), t('oa.design.disable'), { type: 'warning' })
    await disableOaForm(row.id)
    ElMessage.success(t('oa.design.disableDone'))
    void load()
  } catch {
    /* cancel or http notifies */
  }
}

async function doNewVersion(row: OaForm) {
  try {
    await ElMessageBox.confirm(t('oa.design.newVersionConfirm'), t('oa.design.newVersion'), { type: 'info' })
    const draft = await newOaFormVersion(row.id)
    await openEdit(draft)
    void load()
  } catch {
    /* cancel or http notifies */
  }
}

async function doDelete(row: OaForm) {
  try {
    await ElMessageBox.confirm(t('oa.design.deleteConfirm'), t('common.action.delete'), { type: 'warning' })
    await deleteOaForm(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    void load()
  } catch {
    /* cancel or http notifies */
  }
}

// 已发布也可点「编辑」——进入的是它的新版本草稿，不会改动线上正在跑的版本
const editable = (_row: OaForm) => true

const DESIGN_PERM = 'oa:admin:design'

function rowActions(row: OaForm): ActionItem[] {
  const acts: ActionItem[] = []
  if (editable(row)) acts.push({ key: 'edit', tip: 'common.action.edit', perm: DESIGN_PERM })
  if (row.status !== 'published') {
    acts.push({ key: 'publish', tip: 'oa.design.publish', icon: 'Promotion', perm: DESIGN_PERM })
  }
  if (row.status === 'published') {
    acts.push({ key: 'disable', tip: 'oa.design.disable', perm: DESIGN_PERM })
    acts.push({ key: 'newVersion', tip: 'oa.design.newVersion', icon: 'DocumentCopy', perm: DESIGN_PERM })
  }
  if (flowStale(row)) acts.push({ key: 'bindLatest', tip: 'oa.design.bindLatest', icon: 'Link', perm: DESIGN_PERM })
  if (row.status === 'draft') acts.push({ key: 'delete', tip: 'common.action.delete', perm: DESIGN_PERM, dangerRequest: () => ({ title: pickTitle(row), remove: () => deleteOaForm(row.id), onDone: async () => { await void load(); }, }) })
  return acts
}

function onAction(key: string, row: OaForm) {
  if (key === 'edit') {
    if (row.status === 'published') void openPublishedDraft(row)
    else void openEdit(row)
  }
  else if (key === 'publish') void doPublish(row)
  else if (key === 'disable') void doDisable(row)
  else if (key === 'newVersion') void doNewVersion(row)
  else if (key === 'bindLatest') void doBindLatest(row)
  else if (key === 'delete') void doDelete(row)
}

/** 绑定流程落后最新启用版本（可一键绑定最新版） */
const flowStale = (row: OaForm) =>
  Boolean(row.flowDefinitionId && row.flowVersion != null && row.flowLatestVersion != null
    && row.flowLatestVersion > row.flowVersion)

async function doBindLatest(row: OaForm) {
  try {
    await ElMessageBox.confirm(
      t('oa.design.bindLatestConfirm', { version: row.flowLatestVersion }),
      t('oa.design.bindLatest'),
      { type: 'info' },
    )
    await bindLatestFlow(row.id)
    ElMessage.success(t('oa.design.bindLatestDone', { version: row.flowLatestVersion }))
    void load()
  } catch {
    /* cancel or http notifies */
  }
}

function gotoDesign() {
  if (form.flowDefinitionId) emit('goto-def', form.flowDefinitionId)
}

function printPreview() {
  window.print()
}
</script>

<template>
  <div class="oa-form-panel">
    <div class="panel-toolbar">
      <el-input
        v-model="formKeyword"
        :placeholder="t('common.form.placeholderSearch')"
        :prefix-icon="Search"
        clearable
        class="local-filter"
      />
      <el-button v-permission="'oa:admin:design'" type="primary" @click="openCreate">
        {{ t('oa.design.createForm') }}
      </el-button>
      <el-button @click="load">{{ t('common.action.refresh') }}</el-button>
    </div>

    <!-- 表单设计是前端本地过滤的全量列表，没有服务端分页：显式关掉分页条 -->
    <ListTable :columns="columns" :data="filteredForms" :loading="loading" :total="filteredForms.length" :page="1" :size="Math.max(filteredForms.length, 10)" row-key="id" :show-pagination="false">
      <template #category="{ row }">{{ categoryLabel(String(row.category)) }}</template>
      <template #status="{ row }">
        <StatusTag :status="String(row.status)" i18n-prefix="oa.formStatus" />
      </template>
      <template #flowDefinitionId="{ row }">
        <template v-if="row.flowDefinitionId">
          <span>{{ row.flowName || flowNameOf(Number(row.flowDefinitionId)) }} v{{ row.flowVersion ?? 1 }}</span>
          <el-tag v-if="flowStale(row as OaForm)" type="warning" size="small" effect="plain" class="stale-tag">
            {{ t('oa.design.flowStale', { version: row.flowLatestVersion }) }}
          </el-tag>
        </template>
        <span v-else class="muted">{{ t('oa.design.noFlow') }}</span>
      </template>
      <template #publishedAt="{ row }">{{ row.publishedAt || '-' }}</template>
      <template #extraColumns>
        <el-table-column :label="t('common.action.operate')" width="130" fixed="right" align="center" header-align="center">
          <template #default="{ row }">
            <ActionBar :actions="rowActions(row as OaForm)" @select="(key: string) => onAction(key, row as OaForm)" />
          </template>
        </el-table-column>
      </template>
    </ListTable>

    <el-dialog
      v-model="dialogVisible"
      fullscreen
      append-to-body
      class="oa-form-designer-dialog"
      :show-close="false"
      :before-close="beforeClose"
    >
      <template #header>
        <PageHeader :title="editingId ? t('oa.design.editVersionDraft', { ver: editingVersion }) : t('oa.design.createForm')">
          <template #actions>
            <span v-if="savedAt" class="saved-at">{{ t('oa.form.autoSaved', { time: savedAt }) }}</span>
            <el-button @click="onCancelClick">{{ t('common.action.cancel') }}</el-button>
            <el-button :loading="saving" @click="save(true)">{{ t('common.action.save') }}</el-button>
            <el-button
              v-if="editingId && editingStatus === 'draft'"
              v-permission="'oa:admin:design'"
              type="primary"
              :loading="saving"
              @click="saveAndPublish"
            >
              {{ t('oa.design.saveAndPublish') }}
            </el-button>
          </template>
        </PageHeader>
      </template>
      <div class="designer-shell bs-page bs-page--fill">
        <el-alert
          v-if="editingStatus === 'draft' && onlinePublishedRow"
          type="info"
          :closable="false"
          show-icon
          :title="t('oa.design.draftIsolationTip', { ver: editingVersion, onlineVer: onlinePublishedRow.formVersion })"
          class="draft-isolation-tip"
        />
        <div class="designer-topbar bs-page-card">
          <el-form class="topbar-form" label-width="92px" size="default">
            <el-row :gutter="12">
              <el-col :span="4">
                <el-form-item :label="t('oa.design.formKey')">
                  <el-input v-model="form.key" :disabled="Boolean(editingId)" :placeholder="t('oa.design.formKeyTip')" />
                </el-form-item>
              </el-col>
              <el-col :span="6">
                <el-form-item :label="t('oa.design.formName')">
                  <el-input v-model="form.name" />
                </el-form-item>
              </el-col>
              <el-col :span="5">
                <el-form-item :label="t('oa.design.category')">
                  <el-select v-model="form.category" style="width: 100%">
                    <el-option v-for="o in categoryOptions" :key="o.value" :value="o.value" :label="o.label" />
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :span="5">
                <el-form-item :label="t('oa.design.icon')">
                  <el-select v-model="form.icon" filterable :placeholder="t('oa.design.iconTip')">
                    <template #prefix>
                      <el-icon><component :is="iconRegistry[form.icon] ?? iconRegistry.Document" /></el-icon>
                    </template>
                    <el-option v-for="name in iconNames" :key="name" :value="name" :label="name">
                      <div class="icon-option">
                        <el-icon><component :is="iconRegistry[name]" /></el-icon>
                        <span>{{ name }}</span>
                      </div>
                    </el-option>
                  </el-select>
                </el-form-item>
              </el-col>
              <el-col :span="4">
                <el-form-item :label="t('oa.design.sort')">
                  <el-input-number v-model="form.sort" :min="0" :max="999" style="width: 100%" />
                </el-form-item>
              </el-col>
            </el-row>
            <el-row :gutter="12">
              <el-col :span="10">
                <el-form-item :label="t('oa.design.boundFlow')">
                  <div class="flow-bind">
                    <el-select v-model="form.flowDefinitionId" clearable :placeholder="t('oa.design.noFlow')" style="flex: 1">
                      <el-option v-for="d in flowDefs" :key="d.id" :value="d.id" :label="`${d.name} (${d.code})`" />
                    </el-select>
                    <el-button :disabled="!form.flowDefinitionId" @click="gotoDesign">{{ t('oa.design.goDesign') }}</el-button>
                  </div>
                </el-form-item>
              </el-col>
              <el-col :span="14">
                <el-form-item :label="t('oa.design.description')">
                  <el-input v-model="form.description" type="textarea" :rows="1" />
                </el-form-item>
              </el-col>
            </el-row>
            <el-row :gutter="12">
              <el-col :span="24">
                <el-form-item :label="t('oa.design.scope')">
                  <div class="scope-editor">
                    <el-select
                      v-model="form.scope.depts"
                      multiple
                      filterable
                      collapse-tags
                      collapse-tags-tooltip
                      :placeholder="t('oa.design.scopeDepts')"
                    >
                      <el-option
                        v-for="d in scopeDeptOptions"
                        :key="d.id"
                        :value="d.name"
                        :label="d.name"
                      />
                    </el-select>
                    <el-select
                      v-model="form.scope.roles"
                      multiple
                      filterable
                      collapse-tags
                      collapse-tags-tooltip
                      :placeholder="t('oa.design.scopeRoles')"
                    >
                      <el-option
                        v-for="r in scopeRoleOptions"
                        :key="r.code"
                        :value="r.code"
                        :label="r.name"
                      />
                    </el-select>
                    <UserSelect
                      :model-value="(form.scope.users ?? []).map(Number)"
                      multiple
                      :placeholder="t('oa.design.scopeUsers')"
                      @update:model-value="form.scope.users = (Array.isArray($event) ? $event : []).map(String)"
                    />
                  </div>
                  <div class="scope-tip">{{ t('oa.design.scopeTip') }}</div>
                </el-form-item>
              </el-col>
            </el-row>
          </el-form>
        </div>

        <div class="designer-workspace-tabs">
          <el-radio-group v-model="designerTab" size="small">
            <el-radio-button value="form">{{ t('oa.design.fields') }}</el-radio-button>
            <el-radio-button value="preview">{{ t('oa.design.preview') }}</el-radio-button>
            <el-radio-button value="print">{{ t('oa.design.printSettings') }}</el-radio-button>
          </el-radio-group>
          <el-radio-group v-if="designerTab === 'preview'" v-model="previewDevice" size="small">
            <el-radio-button value="desktop">{{ t('oa.design.desktop') }}</el-radio-button>
            <el-radio-button value="mobile">{{ t('oa.design.mobile') }}</el-radio-button>
          </el-radio-group>
          <el-button v-if="designerTab === 'preview' && form.print.enabled" @click="printPreview">{{ t('oa.design.printPreview') }}</el-button>
        </div>
        <FormDesigner v-if="designerTab === 'form'" v-model:fields="form.fields" v-model:sections="form.sections" class="designer-main" />
        <div v-else-if="designerTab === 'preview'" class="designer-main designer-preview" :class="{ 'is-mobile': previewDevice === 'mobile' }">
          <FormRenderer v-model="previewData" :fields="form.fields" :sections="form.sections" :device="previewDevice" />
        </div>
        <div v-else class="designer-main print-settings">
          <el-form label-position="top">
            <el-form-item :label="t('oa.design.printEnabled')"><el-switch v-model="form.print.enabled" /></el-form-item>
            <div class="print-grid">
              <el-form-item :label="t('oa.design.printPaper')">
                <el-select v-model="form.print.pageSize"><el-option value="A4" label="A4" /><el-option value="A3" label="A3" /></el-select>
              </el-form-item>
              <el-form-item :label="t('oa.design.printOrientation')">
                <el-select v-model="form.print.orientation">
                  <el-option :label="t('oa.design.printPortrait')" value="portrait" />
                  <el-option :label="t('oa.design.printLandscape')" value="landscape" />
                </el-select>
              </el-form-item>
              <el-form-item :label="t('oa.design.printMargin')"><el-input-number v-model="form.print.marginMm" :min="5" :max="30" /></el-form-item>
            </div>
            <el-form-item v-for="key in (['showTitle', 'showDescription', 'showInitiator', 'showPrintTime', 'showApprovalHistory'] as const)" :key="key" :label="t(`oa.design.${key}`)">
              <el-switch v-model="form.print[key]" />
            </el-form-item>
          </el-form>
        </div>
      </div>
    </el-dialog>
  </div>
</template>

<style scoped>
.oa-form-panel {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  height: 100%;
  min-height: 0;
}

.panel-toolbar {
  display: flex;
  gap: var(--bs-space-2);
  flex-shrink: 0;
}

.local-filter {
  width: 220px;
}

.scope-editor {
  width: 100%;
  display: flex;
  gap: var(--bs-space-2);
}

.scope-editor .el-select {
  flex: 1;
  min-width: 0;
}

.scope-tip {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  line-height: 1.4;
}

.designer-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

.designer-topbar {
  display: flex;
  gap: var(--bs-space-3);
  flex-shrink: 0;
}

.icon-option {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.topbar-form {
  flex: 1;
  min-width: 0;
}

.topbar-form :deep(.el-form-item) {
  margin-bottom: var(--bs-space-2);
}

.saved-at {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  white-space: nowrap;
}

.designer-main {
  flex: 1;
  min-height: 0;
}

.designer-workspace-tabs {
  display: flex;
  justify-content: space-between;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-2);
}

.designer-preview,
.print-settings {
  overflow-y: auto;
  padding: var(--bs-space-4);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-bg-surface);
}

.designer-preview.is-mobile {
  max-width: 390px;
  margin: 0 auto;
}

.print-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: var(--bs-space-3);
  max-width: var(--bs-layout-form-max-width);
}

.flow-bind {
  display: flex;
  gap: var(--bs-space-2);
  width: 100%;
}

.muted {
  color: var(--bs-color-fg-muted);
}

.stale-tag {
  margin-left: var(--bs-space-1);
}
</style>

<!-- 全屏弹窗 body 布局（teleport 到 body，scoped 不可达，用全局类） -->
<style>
.oa-form-designer-dialog.is-fullscreen {
  display: flex;
  flex-direction: column;
}

.oa-form-designer-dialog .el-dialog__header {
  margin: 0;
  padding: var(--bs-layout-content-padding);
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.oa-form-designer-dialog .el-dialog__body {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  padding: 0;
}

@media (max-width: 900px) {
  .oa-form-designer-dialog .bs-page-header,
  .oa-form-designer-dialog .bs-page-actions {
    flex-wrap: wrap;
  }

  .topbar-form .el-col {
    max-width: 50%;
    flex: 0 0 50%;
  }
}

@media (max-width: 600px) {
  .topbar-form .el-col {
    max-width: 100%;
    flex: 0 0 100%;
  }
}

@media print {
  body * {
    visibility: hidden;
  }

  .designer-preview,
  .designer-preview * {
    visibility: visible;
  }

  .designer-preview {
    position: absolute;
    inset: 0 auto auto 0;
    width: 100%;
    max-width: none;
    margin: 0;
    border: 0;
    background: var(--bs-color-bg-surface);
  }
}

</style>
