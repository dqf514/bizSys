<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import { useListPage } from '@/composables/useListPage'
import { useDictOptions } from '@/composables/useDict'
import Capa8dPanel from '@/modules/quality/components/Capa8dPanel.vue'
import {
  createSupplierAudit,
  exportSupplierAuditTemplates,
  generateSupplierAuditNcrs,
  getSupplierAudit,
  importSupplierAuditTemplates,
  listSupplierAuditTemplates,
  listSupplierAudits,
  listSupplierOverview,
  saveSupplierAuditScores,
  saveSupplierAuditTemplate,
  submitSupplierAudit,
  supplierAuditCounts,
  updateSupplierAudit,
  type SupplierOverviewRow,
} from '@/api/supplier'

defineOptions({ name: 'SupplierAuditList' })

const { t } = useI18n()
const NS = 'crm.supplierMgmt.audit'
const { opts: auditTypeOpts } = useDictOptions('supplier_audit_type')

const searchModel = ref<Record<string, unknown>>({ q: '', audit_type: '' })
const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: `${NS}.searchLabel`, width: 220 },
  { key: 'audit_type', labelKey: `${NS}.auditType`, type: 'select', options: auditTypeOpts.value, width: 170 },
])

const statusKeys = ['draft', 'in_progress', 'rectifying', 'approving', 'done', 'rejected']
const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  ...statusKeys.map((s) => ({ value: s, labelKey: `${NS}.status.${s}`, count: 0 })),
])

const list = useListPage<Record<string, unknown>>({
  fetch: async (params) => {
    const data = await listSupplierAudits(params)
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
})

async function loadCounts() {
  await list.loadCounts(supplierAuditCounts, statusTabs.value)
}

function applySearch() {
  list.query.q = String(searchModel.value.q ?? '')
  list.query.filters = { audit_type: searchModel.value.audit_type || '' }
  list.search()
}
function resetSearch() {
  searchModel.value = { q: '', audit_type: '' }
  list.reset()
}

function typeLabel(v: unknown): string {
  const s = String(v || '')
  const found = auditTypeOpts.value.find((o) => o.value === s)
  return found?.label || s || '-'
}

const columns: ListColumn[] = [
  { prop: 'auditNo', labelKey: `${NS}.auditNo`, width: 150 },
  { prop: 'supplierName', labelKey: `${NS}.supplier`, minWidth: 180, showOverflowTooltip: true },
  { prop: 'auditType', labelKey: `${NS}.auditType`, width: 130 },
  { prop: 'score', labelKey: `${NS}.score`, width: 100 },
  { prop: 'conclusion', labelKey: `${NS}.conclusion`, width: 110 },
  { prop: 'status', labelKey: 'common.form.status', width: 120 },
  { prop: 'auditDate', labelKey: `${NS}.auditDate`, width: 120 },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 170 },
]

/* ---------- 供应商远程选择 ---------- */
const supplierOpts = ref<{ label: string; value: number }[]>([])
async function searchSuppliers(q: string) {
  try {
    const d = await listSupplierOverview({ q: q || '', page: 1, size: 30 })
    supplierOpts.value = d.items.map((s: SupplierOverviewRow) => ({ label: `${s.name} (${s.customerNo})`, value: s.id }))
  } catch {
    supplierOpts.value = []
  }
}

/* ---------- 新建审核 ---------- */
const createDlg = reactive({ visible: false, saving: false })
const createForm = reactive({
  customerId: undefined as number | undefined,
  auditType: 'doc',
  templateCode: 'general_v1',
  auditDate: '',
  auditor: '',
  summary: '',
})
const templates = ref<Record<string, unknown>[]>([])

async function loadTemplates() {
  try {
    const res = await listSupplierAuditTemplates()
    templates.value = res.items
  } catch {
    templates.value = []
  }
}

async function openCreate() {
  createForm.customerId = undefined
  createForm.auditType = 'doc'
  createForm.templateCode = String(templates.value[0]?.code || 'general_v1')
  createForm.auditDate = ''
  createForm.auditor = ''
  createForm.summary = ''
  await Promise.all([loadTemplates(), searchSuppliers('')])
  createDlg.visible = true
}

async function submitCreate() {
  if (!createForm.customerId) {
    ElMessage.warning(t(`${NS}.selectSupplierTip`))
    return
  }
  createDlg.saving = true
  try {
    await createSupplierAudit({ ...createForm })
    ElMessage.success(t('common.message.createSuccess'))
    createDlg.visible = false
    list.refresh()
  } catch {
    /* http notified */
  } finally {
    createDlg.saving = false
  }
}

/* ---------- 详情抽屉 ---------- */
const drawer = reactive({ visible: false, loading: false })
const detailAudit = ref<Record<string, unknown> | null>(null)
interface AuditItemRow {
  id: number
  itemNo: string
  question: string
  vetoFlag: number
  weight: number
  score?: number
  result: string
  evidenceNote: string
}
const detailItems = ref<AuditItemRow[]>([])
const capasDetail = ref<Record<string, unknown>[]>([])
const ncrs = ref<Record<string, unknown>[]>([])
const activeDrawerTab = ref('scores')

const metaForm = reactive({ auditor: '', riskLevel: 'medium', admitTargetStatus: 'qualified', summary: '' })

async function openDetail(aRow: Record<string, unknown>) {
  detailAudit.value = aRow
  drawer.visible = true
  activeDrawerTab.value = 'scores'
  await loadAuditDetail(Number(aRow.id))
}

async function loadAuditDetail(id: number) {
  drawer.loading = true
  try {
    const res = await getSupplierAudit(id)
    detailAudit.value = res.audit
    detailItems.value = res.items.map((it) => ({
      id: Number(it.id || 0),
      itemNo: String(it.itemNo || ''),
      question: String(it.question || ''),
      vetoFlag: Number(it.vetoFlag || 0),
      weight: Number(it.weight || 1),
      score: it.score === null || it.score === undefined ? undefined : Number(it.score),
      result: String(it.result || 'na'),
      evidenceNote: String(it.evidenceNote || ''),
    }))
    capasDetail.value = res.capasDetail || []
    ncrs.value = res.quality?.ncrs || []
    metaForm.auditor = String(res.audit.auditor || '')
    metaForm.riskLevel = String(res.audit.riskLevel || 'medium')
    metaForm.admitTargetStatus = String(res.audit.admitTargetStatus || 'qualified')
    metaForm.summary = String(res.audit.summary || '')
  } catch {
    /* http notified */
  } finally {
    drawer.loading = false
  }
}

async function saveMetaAndScores(showTip = true) {
  if (!detailAudit.value) return false
  const id = Number(detailAudit.value.id)
  drawer.loading = true
  try {
    await updateSupplierAudit(id, { ...metaForm })
    const res = (await saveSupplierAuditScores(
      id,
      detailItems.value.map((it) => ({
        id: it.id,
        score: it.score,
        result: it.result,
        evidenceNote: it.evidenceNote,
      })),
    )) as Record<string, unknown>
    const aud = res.audit as Record<string, unknown>
    detailAudit.value = aud
    detailItems.value = res.items as unknown as AuditItemRow[]
    if (showTip) ElMessage.success(t('common.message.saveSuccess'))
    return true
  } catch {
    return false
  } finally {
    drawer.loading = false
  }
}

async function onSubmitApproval() {
  if (!detailAudit.value) return
  drawer.loading = true
  try {
    const ok = await saveMetaAndScores(false)
    if (!ok) return
    const res = await submitSupplierAudit(Number(detailAudit.value.id))
    detailAudit.value = res
    ElMessage.success(t('common.message.operationSuccess'))
    list.refresh()
  } catch {
    /* http notified */
  } finally {
    drawer.loading = false
  }
}

async function onGenNcrs() {
  if (!detailAudit.value) return
  drawer.loading = true
  try {
    const res = (await generateSupplierAuditNcrs(Number(detailAudit.value.id))) as Record<string, unknown>
    const capas = (res.capasDetail || []) as Record<string, unknown>[]
    const qual = res.quality as { ncrs: Record<string, unknown>[] }
    capasDetail.value = capas
    ncrs.value = qual?.ncrs || []
    detailAudit.value = res.audit as Record<string, unknown>
    ElMessage.success(t(`${NS}.ncrCreatedTip`))
  } catch {
    /* http notified */
  } finally {
    drawer.loading = false
  }
}

/* ---------- 8D 查看弹窗 ---------- */
const capaDlg = reactive({ visible: false, row: {} as Record<string, unknown> })
function openCapa(c: Record<string, unknown>) {
  capaDlg.row = c
  capaDlg.visible = true
}

/* ---------- 模板管理弹窗 ---------- */
interface TplItem {
  itemNo: string
  clauseRef: string
  question: string
  vetoFlag: number
  starFlag: number
  weight: number
}
const tplDlg = reactive({
  visible: false,
  saving: false,
  selected: '',
  code: '',
  name: '',
  passScore: 80,
  items: [] as TplItem[],
})

function openTemplateMgr() {
  tplDlg.visible = true
  void loadTemplates().then(() => {
    const first = templates.value[0]
    if (first) pickTemplate(first)
  })
}

function pickTemplate(tpl: Record<string, unknown>) {
  tplDlg.selected = String(tpl.code || '')
  tplDlg.code = String(tpl.code || '')
  tplDlg.name = String(tpl.name || '')
  tplDlg.passScore = Number(tpl.passScore || 80)
  tplDlg.items = Array.isArray(tpl.items)
    ? (tpl.items as Record<string, unknown>[]).map((it) => ({
        itemNo: String(it.itemNo || ''),
        clauseRef: String(it.clauseRef || ''),
        question: String(it.question || ''),
        vetoFlag: Number(it.vetoFlag || 0),
        starFlag: Number(it.starFlag || 0),
        weight: Number(it.weight || 1),
      }))
    : []
}

function pickTemplateByCode(code: string) {
  const tpl = templates.value.find((x) => x.code === code)
  if (tpl) pickTemplate(tpl)
}

async function saveCurrentTemplate() {
  tplDlg.saving = true
  try {
    await saveSupplierAuditTemplate({
      code: tplDlg.code,
      name: tplDlg.name,
      passScore: tplDlg.passScore,
      items: tplDlg.items,
    })
    ElMessage.success(t('common.message.saveSuccess'))
    await loadTemplates()
  } catch {
    /* http notified */
  } finally {
    tplDlg.saving = false
  }
}

const importInputRef = ref<HTMLInputElement | null>(null)
function triggerImport() {
  importInputRef.value?.click()
}
async function onImportFile(ev: Event) {
  const input = ev.target as HTMLInputElement
  const f = input.files?.[0]
  if (!f) return
  try {
    const txt = await f.text()
    const parsed = JSON.parse(txt) as Record<string, unknown>
    const res = await importSupplierAuditTemplates(parsed)
    ElMessage.success(t(`${NS}.importOk`, { n: res.imported }))
    await loadTemplates()
  } catch {
    ElMessage.error(t(`${NS}.importBadFile`))
  } finally {
    input.value = ''
  }
}

onMounted(() => {
  void loadCounts()
})
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'crm:supplierAudit:edit'" size="small" plain @click="openTemplateMgr">
        {{ t(`${NS}.templateMgr`) }}
      </el-button>
      <el-button v-permission="'crm:supplierAudit:create'" type="primary" size="small" @click="openCreate">
        {{ t(`${NS}.create`) }}
      </el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="applySearch" @reset="resetSearch" />
    </template>

    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="String(list.query.status)" @update:model-value="list.setStatus" />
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
      >
        <template #auditNo="{ row }">
          <el-button link type="primary" @click="openDetail(row)">{{ row.auditNo }}</el-button>
        </template>
        <template #auditType="{ row }">{{ typeLabel(row.auditType) }}</template>
        <template #conclusion="{ row }">
          <el-tag size="small" :type="row.conclusion === 'pass' ? 'success' : row.conclusion === 'conditional' ? 'warning' : row.conclusion === 'fail' ? 'danger' : 'info'">
            {{ row.conclusion ? t(`${NS}.conclusionMap.${row.conclusion}`) : '-' }}
          </el-tag>
        </template>
        <template #status="{ row }">
          <el-tag size="small" effect="light" :type="row.status === 'done' ? 'success' : row.status === 'approving' ? 'warning' : row.status === 'rejected' ? 'danger' : 'info'">
            {{ t(`${NS}.status.${row.status}`) }}
          </el-tag>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 新建审核单弹窗 -->
  <el-dialog v-model="createDlg.visible" :title="t(`${NS}.create`)" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.supplier`)" required>
        <el-select
          v-model="createForm.customerId"
          filterable
          remote
          :remote-method="searchSuppliers"
          style="width: 100%"
        >
          <el-option v-for="o in supplierOpts" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
        <div class="form-tip">{{ t(`${NS}.supplierHint`) }}</div>
      </el-form-item>
      <el-form-item :label="t(`${NS}.auditType`)">
        <el-select v-model="createForm.auditType" style="width: 100%">
          <el-option v-for="o in auditTypeOpts" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.template`)" required>
        <el-select v-model="createForm.templateCode" style="width: 100%">
          <el-option v-for="tp in templates" :key="String(tp.code)" :label="`${tp.name} (v${tp.version})`" :value="String(tp.code)" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.auditDate`)">
        <el-date-picker v-model="createForm.auditDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.auditor`)">
        <el-input v-model="createForm.auditor" maxlength="64" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.summary`)">
        <el-input v-model="createForm.summary" type="textarea" :rows="2" maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="createDlg.saving" @click="submitCreate">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <!-- 审核详情抽屉 -->
  <el-drawer v-model="drawer.visible" :title="String(detailAudit?.auditNo || t(`${NS}.detailTitle`))" size="var(--bs-layout-drawer-xl)">
    <div v-loading="drawer.loading">
      <template v-if="detailAudit">
        <div class="summary-bar">
          <span>{{ t(`${NS}.supplier`) }}: <b>{{ detailAudit.supplierName }}</b></span>
          <span>{{ t(`${NS}.score`) }}: <b>{{ detailAudit.score ?? '-' }}</b></span>
          <el-tag v-if="Number(detailAudit.vetoFailed)" type="danger" size="small">{{ t(`${NS}.vetoTag`) }}</el-tag>
          <el-tag size="small" type="info">{{ t(`${NS}.status.${detailAudit.status}`) }}</el-tag>
        </div>

        <el-tabs v-model="activeDrawerTab">
          <el-tab-pane :label="t(`${NS}.tabScores`)" name="scores">
            <el-form label-position="top" class="meta-form" :disabled="!['draft', 'in_progress', 'rectifying', 'rejected'].includes(String(detailAudit.status))">
              <el-row :gutter="12">
                <el-col :span="6">
                  <el-form-item :label="t(`${NS}.auditor`)"><el-input v-model="metaForm.auditor" /></el-form-item>
                </el-col>
                <el-col :span="6">
                  <el-form-item :label="t(`${NS}.riskLevel`)">
                    <el-select v-model="metaForm.riskLevel" style="width: 100%">
                      <el-option label="low" value="low" />
                      <el-option label="medium" value="medium" />
                      <el-option label="high" value="high" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="6">
                  <el-form-item :label="t(`${NS}.admitTarget`)">
                    <el-select v-model="metaForm.admitTargetStatus" style="width: 100%">
                      <el-option label="qualified" value="qualified" />
                      <el-option label="limited" value="limited" />
                      <el-option label="disabled" value="disabled" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="6">
                  <el-form-item :label="t(`${NS}.summary`)"><el-input v-model="metaForm.summary" maxlength="200" /></el-form-item>
                </el-col>
              </el-row>
            </el-form>

            <el-table :data="detailItems" border size="small">
              <el-table-column prop="itemNo" :label="t(`${NS}.itemNo`)" width="65" />
              <el-table-column prop="question" :label="t(`${NS}.question`)" min-width="240" show-overflow-tooltip />
              <el-table-column :label="t(`${NS}.vetoFlag`)" width="75" align="center">
                <template #default="{ row: item }">
                  <el-tag v-if="item.vetoFlag" type="danger" size="small">VETO</el-tag>
                  <span v-else>-</span>
                </template>
              </el-table-column>
              <el-table-column prop="weight" :label="t(`${NS}.weight`)" width="75" />
              <el-table-column :label="t(`${NS}.resultLabel`)" width="115">
                <template #default="{ row: item }">
                  <el-select v-model="item.result" size="small" :disabled="['approving', 'done'].includes(String(detailAudit?.status))">
                    <el-option label="ok" value="ok" />
                    <el-option label="nc" value="nc" />
                    <el-option label="na" value="na" />
                  </el-select>
                </template>
              </el-table-column>
              <el-table-column :label="t(`${NS}.scoreLabel`)" width="140">
                <template #default="{ row: item }">
                  <el-input-number v-model="item.score" :min="0" :max="100" :precision="0" size="small" :disabled="['approving', 'done'].includes(String(detailAudit?.status))" controls-position="right" />
                </template>
              </el-table-column>
              <el-table-column :label="t(`${NS}.evidenceNote`)" min-width="200">
                <template #default="{ row: item }">
                  <el-input v-model="item.evidenceNote" size="small" :disabled="['approving', 'done'].includes(String(detailAudit?.status))" />
                </template>
              </el-table-column>
            </el-table>

            <div class="drawer-actions">
              <el-button
                v-if="!['approving', 'done'].includes(String(detailAudit.status))"
                v-permission="'crm:supplierAudit:edit'"
                :loading="drawer.loading"
                @click="saveMetaAndScores(true)"
              >
                {{ t('common.action.save') }}
              </el-button>
              <el-button
                v-if="['draft', 'in_progress', 'rectifying', 'rejected'].includes(String(detailAudit.status))"
                v-permission="'crm:supplierAudit:submit'"
                type="primary"
                :loading="drawer.loading"
                @click="onSubmitApproval"
              >
                {{ t('common.action.submitApproval') }}
              </el-button>
            </div>
          </el-tab-pane>

          <el-tab-pane :label="`${t(`${NS}.tabQuality`)} (${ncrs.length})`" name="quality">
            <div class="drawer-actions">
              <el-button v-permission="'crm:supplierAudit:ncr'" type="warning" plain size="small" @click="onGenNcrs">
                {{ t(`${NS}.genNcr`) }}
              </el-button>
            </div>
            <div class="section-title">{{ t(`${NS}.ncrList`) }}</div>
            <el-table :data="ncrs" size="small" border>
              <el-table-column prop="ncrNo" label="NCR" width="160" />
              <el-table-column prop="status" :label="t('common.form.status')" width="120" />
              <el-table-column prop="severity" :label="t(`${NS}.severity`)" width="100" />
            </el-table>
            <div class="section-title">{{ t(`${NS}.capaList`) }}</div>
            <el-table :data="capasDetail" size="small" border>
              <el-table-column prop="capaNo" label="CAPA" width="160" />
              <el-table-column prop="ncrNo" label="NCR" width="150" />
              <el-table-column prop="status" :label="t('common.form.status')" width="110" />
              <el-table-column :label="t('common.action.operate')" width="110">
                <template #default="{ row: capa }">
                  <el-button link type="primary" size="small" @click="openCapa(capa)">8D</el-button>
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane :label="t(`${NS}.tabInfo`)" name="info">
            <el-alert :title="t(`${NS}.flowTip`)" type="info" :closable="false" class="info-alert" />
            <el-descriptions :column="1" border>
              <el-descriptions-item :label="t(`${NS}.auditNo`)">{{ detailAudit.auditNo }}</el-descriptions-item>
              <el-descriptions-item :label="t(`${NS}.template`)">
                {{ detailAudit.templateCode }} (v{{ detailAudit.templateVersion }})
              </el-descriptions-item>
              <el-descriptions-item label="flowInstanceId">{{ detailAudit.flowInstanceId || '-' }}</el-descriptions-item>
              <el-descriptions-item :label="t(`${NS}.summary`)">{{ detailAudit.summary || '-' }}</el-descriptions-item>
            </el-descriptions>
          </el-tab-pane>
        </el-tabs>
      </template>
    </div>
  </el-drawer>

  <!-- 8D 详情弹窗 -->
  <el-dialog v-model="capaDlg.visible" :title="String(capaDlg.row.capaNo || '8D')" width="var(--bs-layout-dialog-lg)" append-to-body>
    <Capa8dPanel :row="capaDlg.row" />
  </el-dialog>

  <!-- 审核模板管理弹窗 -->
  <el-dialog v-model="tplDlg.visible" :title="t(`${NS}.templateMgr`)" width="var(--bs-layout-dialog-xl)" append-to-body>
    <div class="tpl-bar">
      <el-select :model-value="tplDlg.selected" style="width: 260px" @change="(v: string) => pickTemplateByCode(v)">
        <el-option v-for="tp in templates" :key="String(tp.code)" :label="`${tp.name} (v${tp.version})`" :value="String(tp.code)" />
      </el-select>
      <el-button size="small" @click="exportSupplierAuditTemplates()">{{ t(`${NS}.exportJson`) }}</el-button>
      <el-button size="small" @click="triggerImport">{{ t(`${NS}.importJson`) }}</el-button>
      <input ref="importInputRef" type="file" accept=".json" style="display: none" @change="onImportFile" />
    </div>
    <el-form label-position="top">
      <el-row :gutter="12">
        <el-col :span="7">
          <el-form-item label="Code"><el-input v-model="tplDlg.code" maxlength="64" /></el-form-item>
        </el-col>
        <el-col :span="10">
          <el-form-item :label="t(`${NS}.tplName`)"><el-input v-model="tplDlg.name" maxlength="100" /></el-form-item>
        </el-col>
        <el-col :span="7">
          <el-form-item :label="t(`${NS}.passScore`)">
            <el-input-number v-model="tplDlg.passScore" :min="1" :max="100" style="width: 100%" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <el-table :data="tplDlg.items" border size="small" max-height="380">
      <el-table-column :label="t(`${NS}.clauseRef`)" width="120">
        <template #default="{ row: it }"><el-input v-model="it.clauseRef" size="small" /></template>
      </el-table-column>
      <el-table-column :label="t(`${NS}.question`)" min-width="260">
        <template #default="{ row: it }"><el-input v-model="it.question" size="small" /></template>
      </el-table-column>
      <el-table-column :label="t(`${NS}.weight`)" width="110">
        <template #default="{ row: it }"><el-input-number v-model="it.weight" :min="0" size="small" /></template>
      </el-table-column>
      <el-table-column :label="t(`${NS}.vetoFlag`)" width="80" align="center">
        <template #default="{ row: it }">
          <el-checkbox :model-value="!!it.vetoFlag" @update:model-value="(v: string | number | boolean) => (it.vetoFlag = v ? 1 : 0)" />
        </template>
      </el-table-column>
    </el-table>
    <template #footer>
      <el-button @click="tplDlg.visible = false">{{ t('common.action.close') }}</el-button>
      <el-button v-permission="'crm:supplierAudit:edit'" type="primary" :loading="tplDlg.saving" @click="saveCurrentTemplate">
        {{ t('common.action.save') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.form-tip {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.summary-bar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
  margin-bottom: var(--bs-space-3);
  flex-wrap: wrap;
}

.drawer-actions {
  margin-top: var(--bs-space-3);
  display: flex;
  gap: var(--bs-space-2);
  justify-content: flex-end;
}

.section-title {
  margin: var(--bs-space-3) 0 var(--bs-space-2);
  font-weight: 600;
}

.info-alert {
  margin-bottom: var(--bs-space-3);
}

.tpl-bar {
  display: flex;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
}
</style>
