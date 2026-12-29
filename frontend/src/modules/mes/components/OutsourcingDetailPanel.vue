<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { OsNodeRow } from '@/api/mes'
import {
  addOsCustomNode,
  addOsHandover,
  confirmOsHandover,
  confirmOsNode,
  archiveOutsourcing,
  createOsPurchaseDrafts,
  getOsTrace,
  listOsNodes,
  skipOsNode,
  updateOsProgress,
} from '@/api/mes'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import { useAuthStore } from '@/stores/auth'

defineOptions({ name: 'OutsourcingDetailPanel' })

const props = defineProps<{
  row: Record<string, unknown>
  reload: () => Promise<void>
}>()

const { t } = useI18n()
const auth = useAuthStore()

const NS = 'mes.osExt'
const osId = computed(() => Number(props.row.id || 0))
const isArchived = computed(() => Boolean(props.row.archivedAt))
const canEdit = computed(() => auth.hasPerm('mes:outsourcing:edit') && !isArchived.value)

const activeTab = ref('nodes')
const loading = ref(false)
const nodes = ref<OsNodeRow[]>([])
const trace = ref<Record<string, unknown> | null>(null)
const traceLoading = ref(false)

const handovers = computed(() => {
  const t0 = trace.value?.handovers
  return Array.isArray(t0) ? (t0 as Record<string, unknown>[]) : []
})

interface NamedItems {
  [key: string]: unknown
}
function subList(key: string, sub?: string): NamedItems[] {
  const root = (trace.value?.[key] ?? []) as unknown
  const val = sub && root && typeof root === 'object' ? (root as NamedItems)[sub] : root
  return Array.isArray(val) ? (val as NamedItems[]) : []
}

const nodeColumns: ListColumn[] = [
  { prop: 'nodeSeq', labelKey: `${NS}.colSeq`, width: 60 },
  { prop: 'nodeName', labelKey: `${NS}.colNode`, minWidth: 160 },
  { prop: 'status', labelKey: 'common.form.status', width: 100, slot: 'nodeStatus' },
  { prop: 'externalProgressPct', labelKey: `${NS}.progressPct`, width: 100 },
  { prop: 'planDate', labelKey: `${NS}.planDate`, width: 110 },
  { prop: 'actualDate', labelKey: `${NS}.actualDate`, width: 110 },
  { prop: 'confirmedBy', labelKey: `${NS}.confirmedBy`, width: 110 },
  { prop: 'externalReportNote', labelKey: `${NS}.note`, minWidth: 180, showOverflowTooltip: true },
]

const handoverColumns: ListColumn[] = [
  { prop: 'handoverNo', labelKey: `${NS}.handoverNo`, width: 150 },
  { prop: 'quantity', labelKey: `${NS}.quantity`, width: 90 },
  { prop: 'status', labelKey: 'common.form.status', width: 110, slot: 'hoStatus' },
  { prop: 'projectBy', labelKey: `${NS}.partProject`, width: 100 },
  { prop: 'warehouseBy', labelKey: `${NS}.partWarehouse`, width: 100 },
  { prop: 'supplierBy', labelKey: `${NS}.partSupplier`, width: 100 },
]

const simpleColumns = {
  reqs: [
    { prop: 'requestNo', labelKey: `${NS}.reqNo`, minWidth: 140 },
    { prop: 'title', labelKey: `${NS}.titleField`, minWidth: 180 },
    { prop: 'status', labelKey: 'common.form.status', width: 110 },
  ],
  cons: [
    { prop: 'contractNo', labelKey: `${NS}.contractNo`, minWidth: 140 },
    { prop: 'name', labelKey: `${NS}.titleField`, minWidth: 180 },
    { prop: 'status', labelKey: 'common.form.status', width: 110 },
  ],
  ins: [
    { prop: 'inspectionNo', labelKey: `${NS}.inspectionNo`, minWidth: 150 },
    { prop: 'status', labelKey: 'common.form.status', width: 100 },
    { prop: 'result', labelKey: `${NS}.inspectionResult`, width: 100 },
    { prop: 'ncHandling', labelKey: `${NS}.ncHandling`, width: 110 },
  ],
  ncrs: [
    { prop: 'ncrNo', labelKey: `${NS}.ncrNo`, minWidth: 140 },
    { prop: 'status', labelKey: 'common.form.status', width: 110 },
    { prop: 'severity', labelKey: `${NS}.severity`, width: 100 },
    { prop: 'disposition', labelKey: `${NS}.disposition`, minWidth: 130 },
  ],
  capas: [
    { prop: 'capaNo', labelKey: `${NS}.capaNo`, minWidth: 140 },
    { prop: 'ncrNo', labelKey: `${NS}.ncrNo`, minWidth: 140 },
    { prop: 'status', labelKey: 'common.form.status', width: 110 },
  ],
  versions: [
    { prop: 'revisionNo', labelKey: `${NS}.versionNo`, width: 100 },
    { prop: 'status', labelKey: 'common.form.status', width: 110 },
    { prop: 'fileName', labelKey: `${NS}.fileName`, minWidth: 180 },
  ],
  costs: [
    { prop: 'costType', labelKey: `${NS}.costType`, width: 120 },
    { prop: 'amount', labelKey: `${NS}.costAmount`, width: 130 },
    { prop: 'note', labelKey: `${NS}.note`, minWidth: 200 },
  ],
  changes: [
    { prop: 'changeNo', labelKey: `${NS}.changeNo`, minWidth: 140 },
    { prop: 'status', labelKey: 'common.form.status', width: 110 },
    { prop: 'title', labelKey: `${NS}.titleField`, minWidth: 180 },
  ],
} as Record<string, ListColumn[]>

async function loadNodes() {
  if (!osId.value) return
  loading.value = true
  try {
    const data = await listOsNodes(osId.value)
    nodes.value = data.items
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

async function loadTrace() {
  if (!osId.value) return
  traceLoading.value = true
  try {
    trace.value = await getOsTrace(osId.value)
  } catch {
    /* http notified */
  } finally {
    traceLoading.value = false
  }
}

async function refreshAll() {
  await Promise.all([loadNodes(), loadTrace()])
}

onMounted(() => {
  void refreshAll()
})

/* ---------- 节点操作 ---------- */

const confirmDlg = reactive({ visible: false, code: '', name: '', remark: '', ownerName: '', noMaterialHandover: false })
function openConfirmNode(n: OsNodeRow) {
  confirmDlg.code = String(n.nodeCode || '')
  confirmDlg.name = String(n.nodeName || '')
  confirmDlg.remark = ''
  confirmDlg.ownerName = ''
  confirmDlg.noMaterialHandover = false
  confirmDlg.visible = true
}
async function submitConfirmNode() {
  loading.value = true
  try {
    await confirmOsNode(osId.value, confirmDlg.code, {
      remark: confirmDlg.remark,
      ownerName: confirmDlg.ownerName,
      noMaterialHandover: confirmDlg.noMaterialHandover,
    })
    confirmDlg.visible = false
    ElMessage.success(t('common.message.operationSuccess'))
    await refreshAll()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

const progDlg = reactive({ visible: false, code: '', note: '', pct: 0, expected: '' })
function openProgress(n: OsNodeRow) {
  progDlg.code = String(n.nodeCode || '')
  progDlg.note = ''
  progDlg.pct = Number(n.externalProgressPct ?? 0)
  progDlg.expected = String(n.planDate || '')
  progDlg.visible = true
}
async function submitProgress() {
  if (!progDlg.note.trim()) {
    ElMessage.warning(t(`${NS}.noteRequired`))
    return
  }
  loading.value = true
  try {
    await updateOsProgress(osId.value, progDlg.code, {
      note: progDlg.note,
      progressPct: progDlg.pct,
      expectedFinishDate: progDlg.expected || undefined,
    })
    progDlg.visible = false
    ElMessage.success(t('common.message.operationSuccess'))
    await refreshAll()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

async function doSkip(n: OsNodeRow) {
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.skipReasonPrompt`), t(`${NS}.skipNode`), {
      inputValidator: (v) => (v && v.trim() ? true : t(`${NS}.skipReasonRequired`)),
    })
    await skipOsNode(osId.value, String(n.nodeCode || ''), value.trim())
    ElMessage.success(t('common.message.operationSuccess'))
    await refreshAll()
  } catch {
    /* cancelled or http error */
  }
}

async function addCustomNode() {
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.customNodePrompt`), t(`${NS}.addCustomNode`), {
      inputValidator: (v) => (v && v.trim() ? true : t(`${NS}.skipReasonRequired`)),
    })
    await addOsCustomNode(osId.value, { nodeName: value.trim() })
    ElMessage.success(t('common.message.operationSuccess'))
    await refreshAll()
  } catch {
    /* cancelled */
  }
}

/* ---------- 采购链草稿 ---------- */

async function genPurchaseDraft(withContract: boolean) {
  loading.value = true
  try {
    await createOsPurchaseDrafts(osId.value, withContract)
    ElMessage.success(t(`${NS}.purchaseDraftOk`))
    await refreshAll()
    await props.reload()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

/* ---------- 交接 ---------- */

const hoDlg = reactive({ visible: false, quantity: 1, stockOrderId: undefined as number | undefined, remark: '' })
function openHandover() {
  hoDlg.quantity = Number(props.row.qty || 1)
  hoDlg.stockOrderId = undefined
  hoDlg.remark = ''
  hoDlg.visible = true
}
async function submitHandover() {
  loading.value = true
  try {
    await addOsHandover(osId.value, {
      quantity: hoDlg.quantity,
      stockOrderId: hoDlg.stockOrderId,
      remark: hoDlg.remark,
    })
    hoDlg.visible = false
    ElMessage.success(t('common.message.operationSuccess'))
    await refreshAll()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}
async function doConfirmHo(ho: Record<string, unknown>, part: string) {
  try {
    await confirmOsHandover(osId.value, Number(ho.id || 0), part)
    ElMessage.success(t('common.message.operationSuccess'))
    await refreshAll()
  } catch {
    /* http notified */
  }
}

/* ---------- 归档 ---------- */

async function doArchive() {
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.archivePrompt`), t(`${NS}.archive`), {
      inputValue: '',
    })
    await archiveOutsourcing(osId.value, value || '')
    ElMessage.success(t('common.message.operationSuccess'))
    await props.reload()
    await refreshAll()
  } catch {
    /* cancelled */
  }
}
</script>

<template>
  <div class="os-ext-panel">
    <el-alert
      v-if="isArchived"
      :title="t(`${NS}.archivedBanner`, { at: String(row.archivedAt || '') })"
      type="warning"
      :closable="false"
      class="os-ext-banner"
    />
    <el-tabs v-model="activeTab" class="os-ext-tabs">
      <el-tab-pane :label="`${t(`${NS}.tabNodes`)} (${nodes.length})`" name="nodes">
        <div class="tab-toolbar">
          <el-button v-if="canEdit" size="small" plain @click="addCustomNode">
            {{ t(`${NS}.addCustomNode`) }}
          </el-button>
        </div>
        <ListTable :columns="nodeColumns" :data="nodes" :loading="loading" :show-pagination="false" row-key="id">
          <template #nodeStatus="{ row: n }">
            <el-tag size="small" :type="n.status === 'done' ? 'success' : n.status === 'doing' ? 'primary' : n.status === 'skipped' ? 'info' : ''">
              {{ n.statusText }}
            </el-tag>
          </template>
          <template #extraColumns>
            <el-table-column v-if="canEdit" :label="t('common.action.operate')" width="210" fixed="right">
              <template #default="{ row: n }">
                <el-button v-if="n.status !== 'done' && n.status !== 'skipped'" link type="primary" size="small" @click="openConfirmNode(n)">
                  {{ t(`${NS}.confirmNode`) }}
                </el-button>
                <el-button v-if="n.status !== 'done' && n.status !== 'skipped'" link type="primary" size="small" @click="openProgress(n)">
                  {{ t(`${NS}.reportProgress`) }}
                </el-button>
                <el-button v-if="n.status === 'pending' || n.status === 'doing'" link type="info" size="small" @click="doSkip(n)">
                  {{ t(`${NS}.skipNode`) }}
                </el-button>
              </template>
            </el-table-column>
          </template>
          <template #cardFooter="{ row: n }">
            <el-button v-if="canEdit && n.status !== 'done' && n.status !== 'skipped'" size="small" link type="primary" @click="openConfirmNode(n)">
              {{ t(`${NS}.confirmNode`) }}
            </el-button>
            <el-button v-if="canEdit && n.status !== 'done' && n.status !== 'skipped'" size="small" link type="primary" @click="openProgress(n)">
              {{ t(`${NS}.reportProgress`) }}
            </el-button>
          </template>
        </ListTable>
      </el-tab-pane>

      <el-tab-pane :label="t(`${NS}.tabPurchase`)" name="purchase">
        <el-alert :title="t(`${NS}.purchaseTip`)" type="info" :closable="false" class="os-ext-banner" />
        <div class="tab-toolbar">
          <el-button v-if="canEdit" size="small" type="primary" plain :loading="loading" @click="genPurchaseDraft(false)">
            {{ t(`${NS}.genRequestDraft`) }}
          </el-button>
          <el-button v-if="canEdit" size="small" type="primary" plain :loading="loading" @click="genPurchaseDraft(true)">
            {{ t(`${NS}.genBothDrafts`) }}
          </el-button>
        </div>
        <div class="section-subtitle">{{ t(`${NS}.reqListTitle`) }}</div>
        <ListTable :columns="simpleColumns.reqs || []" :data="subList('purchaseChain', 'requests')" :show-pagination="false" />
        <div class="section-subtitle">{{ t(`${NS}.contractListTitle`) }}</div>
        <ListTable :columns="simpleColumns.cons || []" :data="subList('purchaseChain', 'contracts')" :show-pagination="false" />
      </el-tab-pane>

      <el-tab-pane :label="`${t(`${NS}.tabHandover`)} (${handovers.length})`" name="handover">
        <div class="tab-toolbar">
          <el-button v-if="canEdit" size="small" type="primary" plain @click="openHandover">
            {{ t(`${NS}.addHandover`) }}
          </el-button>
        </div>
        <ListTable :columns="handoverColumns" :data="handovers" :show-pagination="false" row-key="id">
          <template #hoStatus="{ row: ho }">
            <el-tag size="small" :type="ho.status === 'confirmed' ? 'success' : 'warning'">{{ ho.statusText }}</el-tag>
          </template>
          <template #extraColumns>
            <el-table-column v-if="canEdit" :label="t('common.action.operate')" width="210" fixed="right">
              <template #default="{ row: ho }">
                <template v-if="ho.status !== 'cancelled' && ho.status !== 'confirmed'">
                  <el-button v-if="!ho.projectBy" link type="primary" size="small" @click="doConfirmHo(ho, 'project')">
                    {{ t(`${NS}.partProject`) }}
                  </el-button>
                  <el-button v-if="!ho.warehouseBy" link type="primary" size="small" @click="doConfirmHo(ho, 'warehouse')">
                    {{ t(`${NS}.partWarehouse`) }}
                  </el-button>
                  <el-button v-if="!ho.supplierBy" link type="primary" size="small" @click="doConfirmHo(ho, 'supplier')">
                    {{ t(`${NS}.partSupplier`) }}
                  </el-button>
                </template>
              </template>
            </el-table-column>
          </template>
          <template #cardFooter="{ row: ho }">
            <template v-if="canEdit && ho.status !== 'cancelled' && ho.status !== 'confirmed'">
              <el-button v-if="!ho.projectBy" link type="primary" size="small" @click="doConfirmHo(ho, 'project')">
                {{ t(`${NS}.partProject`) }}
              </el-button>
              <el-button v-if="!ho.warehouseBy" link type="primary" size="small" @click="doConfirmHo(ho, 'warehouse')">
                {{ t(`${NS}.partWarehouse`) }}
              </el-button>
              <el-button v-if="!ho.supplierBy" link type="primary" size="small" @click="doConfirmHo(ho, 'supplier')">
                {{ t(`${NS}.partSupplier`) }}
              </el-button>
            </template>
          </template>
        </ListTable>
      </el-tab-pane>

      <el-tab-pane :label="t(`${NS}.tabQuality`)" name="quality">
        <div class="section-subtitle">{{ t(`${NS}.insListTitle`) }}</div>
        <ListTable :columns="simpleColumns.ins || []" :data="subList('inspections')" :show-pagination="false" />
        <div class="section-subtitle">{{ t(`${NS}.ncrListTitle`) }} ({{ subList('ncrs').length }})</div>
        <ListTable :columns="simpleColumns.ncrs || []" :data="subList('ncrs')" :show-pagination="false" />
        <div class="section-subtitle">{{ t(`${NS}.capaListTitle`) }} ({{ subList('capas').length }})</div>
        <ListTable :columns="simpleColumns.capas || []" :data="subList('capas')" :show-pagination="false" />
      </el-tab-pane>

      <el-tab-pane :label="t(`${NS}.tabTrace`)" name="trace" lazy>
        <div v-loading="traceLoading">
          <el-descriptions v-if="trace?.quadruple" :column="2" border size="small" class="os-ext-banner">
            <el-descriptions-item :label="t('mes.outsourcing.field.order_no')">
              {{ (trace.quadruple as NamedItems).orderNo }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('mes.outsourcing.field.project_no')">
              {{ (trace.quadruple as NamedItems).projectNo }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('mes.outsourcing.field.part_no')">
              {{ (trace.quadruple as NamedItems).partNo }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('mes.outsourcing.field.revision')">
              {{ (trace.quadruple as NamedItems).revision }}
            </el-descriptions-item>
          </el-descriptions>

          <div class="section-subtitle">{{ t(`${NS}.digitalVersionList`) }}</div>
          <ListTable :columns="simpleColumns.versions || []" :data="subList('digitalVersions')" :show-pagination="false" />

          <div class="section-subtitle">{{ t(`${NS}.changeListTitle`) }}</div>
          <ListTable :columns="simpleColumns.changes || []" :data="subList('changeRequests')" :show-pagination="false" />

          <div class="section-subtitle">{{ t(`${NS}.costListTitle`) }}</div>
          <ListTable :columns="simpleColumns.costs || []" :data="subList('costs')" :show-pagination="false" />

          <div v-if="row.status === 'accepted' && !isArchived && canEdit" class="archive-bar">
            <el-button type="warning" plain size="small" @click="doArchive">
              {{ t(`${NS}.archive`) }}
            </el-button>
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="confirmDlg.visible" :title="confirmDlg.name" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.ownerNameLabel`)">
          <el-input v-model="confirmDlg.ownerName" maxlength="64" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.remarkLabel`)">
          <el-input v-model="confirmDlg.remark" type="textarea" :rows="3" maxlength="500" />
        </el-form-item>
        <el-form-item v-if="confirmDlg.code === 'material_issue'">
          <el-checkbox v-model="confirmDlg.noMaterialHandover">{{ t(`${NS}.noMaterialHandover`) }}</el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="confirmDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="loading" @click="submitConfirmNode">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="progDlg.visible" :title="t(`${NS}.reportProgress`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.note`)" required>
          <el-input v-model="progDlg.note" type="textarea" :rows="3" maxlength="500" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.progressPct`)">
          <el-input-number v-model="progDlg.pct" :min="0" :max="100" :precision="0" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.expectedFinish`)">
          <el-date-picker v-model="progDlg.expected" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="progDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="loading" @click="submitProgress">{{ t('common.action.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="hoDlg.visible" :title="t(`${NS}.addHandover`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.quantity`)">
          <el-input-number v-model="hoDlg.quantity" :min="0" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.stockOrderId`)">
          <el-input-number v-model="hoDlg.stockOrderId" :min="1" :precision="0" controls-position="right" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.remarkLabel`)">
          <el-input v-model="hoDlg.remark" type="textarea" :rows="2" maxlength="200" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="hoDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="loading" @click="submitHandover">{{ t('common.action.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>
<style scoped>
.os-ext-panel {
  margin-top: var(--bs-space-4);
  border-top: 1px solid var(--bs-color-border-subtle);
  padding-top: var(--bs-space-3);
}

.os-ext-banner {
  margin-bottom: var(--bs-space-3);
}

.tab-toolbar {
  display: flex;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-2);
}

.section-subtitle {
  margin: var(--bs-space-3) 0 var(--bs-space-2);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.archive-bar {
  margin-top: var(--bs-space-3);
  display: flex;
  justify-content: flex-end;
}
</style>
