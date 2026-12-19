<script setup lang="ts">
/**
 * 量值溯源链（0.45.0 B1b）。
 *
 * 层级固定：器具 1 → 校准机构 2 → 社会公用标准 3 → 国家基准 4；边只能连相邻层级。
 * 完整性校验：缺级 / 机构缺 CNAS / 证书或资质过期 / 边缺证书号。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import {
  createTraceEdge,
  createTraceNode,
  deleteTraceEdge,
  deleteTraceNode,
  getTraceChain,
  getInstrumentOptions,
  getTraceIntegrity,
  getTraceNodeOptions,
  importTraceFromCerts,
  listTraceEdges,
  listTraceNodes,
  updateTraceNode,
} from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { TraceEdgeRow, TraceNodeRow } from '@/api/types'

defineOptions({ name: 'MetrologyTraceList' })

const NS = 'asset.metrologyTrace'
const { t } = useI18n()
const tab = ref<'node' | 'edge' | 'integrity'>('node')

const nodes = ref<TraceNodeRow[]>([])
const edges = ref<TraceEdgeRow[]>([])
const integrity = ref<{ total: number; complete: number; incomplete: number; risky: number; rows: Array<TraceNodeRow & { gaps: string[]; warnings: string[]; complete: boolean; ok: boolean }> } | null>(null)
const loading = ref(false)

const nodeMap = computed(() => Object.fromEntries(nodes.value.map((n) => [n.id, n])))

const nodeColumns: ListColumn[] = [
  { prop: 'nodeTypeText', width: 120 },
  { prop: 'level', width: 80 },
  { prop: 'code', minWidth: 150, showOverflowTooltip: true },
  { prop: 'name', minWidth: 200, showOverflowTooltip: true },
  { prop: 'orgType', width: 120 },
  { prop: 'cnasNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'validTo', width: 115 },
  { prop: 'enabled', width: 90, slot: 'enabled' },
]

const edgeColumns: ListColumn[] = [
  { prop: 'fromNodeId', width: 180, slot: 'from' },
  { prop: 'toNodeId', width: 180, slot: 'to' },
  { prop: 'certNo', minWidth: 160, showOverflowTooltip: true },
  { prop: 'calDate', width: 115 },
  { prop: 'validTo', width: 115 },
  { prop: 'primaryEdge', width: 100, slot: 'primary' },
]

const integrityColumns: ListColumn[] = [
  { prop: 'name', minWidth: 200, showOverflowTooltip: true },
  { prop: 'nodeTypeText', width: 110 },
  { prop: 'gaps', minWidth: 220, slot: 'gaps' },
  { prop: 'warnings', minWidth: 260, slot: 'warnings' },
  { prop: 'ok', width: 90, slot: 'ok' },
]

async function loadNodes() {
  const data = await listTraceNodes()
  nodes.value = data.items ?? []
}

async function loadEdges() {
  const data = await listTraceEdges()
  edges.value = data.items ?? []
}

async function loadIntegrity() {
  integrity.value = await getTraceIntegrity()
}

async function load() {
  loading.value = true
  try {
    await Promise.all([loadNodes(), loadEdges(), loadIntegrity()])
  } catch {
    /* http 已提示 */
  } finally {
    loading.value = false
  }
}

function fetchNodes(q: string) {
  return getTraceNodeOptions(q).then((data) =>
    (data.items ?? []).map((i) => ({ id: Number(i.id), label: `${i.name} (${i.nodeType})` })),
  )
}

function fetchInstruments(q: string) {
  return getInstrumentOptions(q).then((data) =>
    (data.items ?? []).map((i) => ({ id: i.code, label: `${i.code} · ${i.name}`, sub: i.statusText })),
  )
}

/* ---------------- 节点 ---------------- */

interface NodeForm {
  nodeType: string
  instrumentNo: string
  code: string
  name: string
  orgType: string
  cnasNo: string
  scope: string
  address: string
  contact: string
  certNo: string
  validFrom: string
  validTo: string
  remark: string
}

const nodeDialog = reactive({ visible: false, saving: false, id: 0 })
const nodeForm = reactive<NodeForm>({
  nodeType: 'org',
  instrumentNo: '',
  code: '',
  name: '',
  orgType: '',
  cnasNo: '',
  scope: '',
  address: '',
  contact: '',
  certNo: '',
  validFrom: '',
  validTo: '',
  remark: '',
})

function resetNodeForm() {
  Object.assign(nodeForm, {
    nodeType: 'org',
    instrumentNo: '',
    code: '',
    name: '',
    orgType: '',
    cnasNo: '',
    scope: '',
    address: '',
    contact: '',
    certNo: '',
    validFrom: '',
    validTo: '',
    remark: '',
  })
}

function openNodeCreate() {
  resetNodeForm()
  nodeDialog.id = 0
  nodeDialog.visible = true
}

function openNodeEdit(row: TraceNodeRow) {
  resetNodeForm()
  nodeDialog.id = row.id
  Object.assign(nodeForm, {
    nodeType: row.nodeType,
    code: row.code,
    name: row.name,
    orgType: row.orgType,
    cnasNo: row.cnasNo,
    validTo: row.validTo,
  })
  nodeDialog.visible = true
}

async function saveNode() {
  if (!nodeForm.name) {
    ElMessage.warning(t(`${NS}.requiredNode`))
    return
  }
  nodeDialog.saving = true
  try {
    if (nodeDialog.id) {
      await updateTraceNode(nodeDialog.id, { ...nodeForm })
    } else {
      await createTraceNode({ ...nodeForm })
    }
    ElMessage.success(t('common.message.saveSuccess'))
    nodeDialog.visible = false
    await load()
  } catch {
    /* http 已提示 */
  } finally {
    nodeDialog.saving = false
  }
}

function nodeActions(row: TraceNodeRow): ActionItem[] {
  return [
    { key: 'chain', tip: `${NS}.action.chain`, icon: 'Connection' },
    { key: 'edit', tip: 'common.action.edit', icon: 'Edit', perm: 'asset:metrologyTrace:edit' },
    {
      key: 'delete',
      tip: 'common.action.delete',
      icon: 'Delete',
      danger: true,
      perm: 'asset:metrologyTrace:delete',
      dangerRequest: () => ({
        title: row.name || row.code,
        remove: () => deleteTraceNode(row.id),
        onDone: () => load(),
      }),
    },
  ]
}

async function onNodeAction(key: string, row: TraceNodeRow) {
  if (key === 'chain') return openChain(row)
  if (key === 'edit') return openNodeEdit(row)
  if (key === 'delete') {
    await ElMessageBox.confirm(t(`${NS}.deleteNodeConfirm`), t('common.action.delete'), { type: 'warning' })
    await deleteTraceNode(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    await load()
  }
}

/* ---------------- 边 ---------------- */

interface EdgeForm {
  fromNodeId: number | null
  toNodeId: number | null
  certNo: string
  calDate: string
  validTo: string
  measureRange: string
  uncertainty: string
  remark: string
}

const edgeDialog = reactive({ visible: false, saving: false })
const edgeForm = reactive<EdgeForm>({
  fromNodeId: null,
  toNodeId: null,
  certNo: '',
  calDate: '',
  validTo: '',
  measureRange: '',
  uncertainty: '',
  remark: '',
})

function openEdgeCreate() {
  Object.assign(edgeForm, {
    fromNodeId: null,
    toNodeId: null,
    certNo: '',
    calDate: '',
    validTo: '',
    measureRange: '',
    uncertainty: '',
    remark: '',
  })
  edgeDialog.visible = true
}

async function saveEdge() {
  if (!edgeForm.fromNodeId || !edgeForm.toNodeId) {
    ElMessage.warning(t(`${NS}.requiredEdge`))
    return
  }
  edgeDialog.saving = true
  try {
    await createTraceEdge({ ...edgeForm })
    ElMessage.success(t('common.message.saveSuccess'))
    edgeDialog.visible = false
    await load()
  } catch {
    /* http 已提示 */
  } finally {
    edgeDialog.saving = false
  }
}

async function removeEdge(row: TraceEdgeRow) {
  await ElMessageBox.confirm(t(`${NS}.deleteEdgeConfirm`), t('common.action.delete'), { type: 'warning' })
  await deleteTraceEdge(row.id)
  ElMessage.success(t('common.message.deleteSuccess'))
  await load()
}

/* ---------------- 链路 ---------------- */

const chainDrawer = reactive({ visible: false, loading: false, title: '', data: null as null | {
  steps: Array<TraceNodeRow & { upEdge: TraceEdgeRow | null }>
  missing: string[]
  complete: boolean
  integrity: { gaps: string[]; warnings: string[]; complete: boolean; ok: boolean }
} })

async function openChain(row: TraceNodeRow) {
  chainDrawer.visible = true
  chainDrawer.loading = true
  chainDrawer.title = row.name
  try {
    chainDrawer.data = await getTraceChain(row.id)
  } catch {
    chainDrawer.data = null
  } finally {
    chainDrawer.loading = false
  }
}

async function doImport() {
  const result = await importTraceFromCerts()
  ElMessage.success(t(`${NS}.importDone`, result))
  await load()
}

onMounted(() => {
  void load()
})
</script>

<template>
  <div class="bs-page bs-page--fill">
    <el-tabs v-model="tab" class="trace-tabs">
      <el-tab-pane :label="t(`${NS}.tabNode`)" name="node">
        <ListPage :title="t(`${NS}.title`)" :loading="loading">
          <template #actions>
            <el-button v-permission="'asset:metrologyTrace:create'" type="primary" @click="openNodeCreate">
              {{ t(`${NS}.createNode`) }}
            </el-button>
            <el-button v-permission="'asset:metrologyTrace:create'" @click="doImport">
              {{ t(`${NS}.importCerts`) }}
            </el-button>
          </template>
          <template #table>
            <ListTable :columns="nodeColumns" :data="nodes" :loading="loading" :show-pagination="false" row-key="id">
              <template #enabled="{ row }">
                <el-tag size="small" :type="row.enabled ? 'success' : 'info'">
                  {{ row.enabled ? t(`${NS}.enabled`) : t(`${NS}.disabled`) }}
                </el-tag>
              </template>
              <template #extraColumns>
                <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
                  <template #default="{ row }">
                    <ActionBar :actions="nodeActions(row)" @select="(k: string) => onNodeAction(k, row)" />
                  </template>
                </el-table-column>
              </template>
              <template #cardFooter="{ row }">
                <ActionBar :actions="nodeActions(row)" @select="(k: string) => onNodeAction(k, row)" />
              </template>
            </ListTable>
          </template>
        </ListPage>
      </el-tab-pane>

      <el-tab-pane :label="t(`${NS}.tabEdge`)" name="edge">
        <ListPage :title="t(`${NS}.edgeTitle`)" :loading="loading">
          <template #actions>
            <el-button v-permission="'asset:metrologyTrace:create'" type="primary" @click="openEdgeCreate">
              {{ t(`${NS}.createEdge`) }}
            </el-button>
          </template>
          <template #table>
            <ListTable :columns="edgeColumns" :data="edges" :loading="loading" :show-pagination="false" row-key="id">
              <template #from="{ row }">{{ nodeMap[row.fromNodeId]?.name || row.fromNodeId }}</template>
              <template #to="{ row }">{{ nodeMap[row.toNodeId]?.name || row.toNodeId }}</template>
              <template #primary="{ row }">
                <el-tag v-if="row.primaryEdge" size="small" type="success">{{ t(`${NS}.primary`) }}</el-tag>
              </template>
              <template #extraColumns>
                <el-table-column :label="t('common.action.operate')" width="90" fixed="right">
                  <template #default="{ row }">
                    <el-button link type="danger" size="small" v-permission="'asset:metrologyTrace:delete'" @click="removeEdge(row)">
                      {{ t('common.action.delete') }}
                    </el-button>
                  </template>
                </el-table-column>
              </template>
              <template #cardFooter="{ row }">
                <el-button link type="danger" size="small" v-permission="'asset:metrologyTrace:delete'" @click="removeEdge(row)">
                  {{ t('common.action.delete') }}
                </el-button>
              </template>
            </ListTable>
          </template>
        </ListPage>
      </el-tab-pane>

      <el-tab-pane :label="t(`${NS}.tabIntegrity`)" name="integrity">
        <div class="trace-integrity">
          <div class="trace-stats">
            <span>{{ t(`${NS}.statTotal`) }} {{ integrity?.total ?? '-' }}</span>
            <span>{{ t(`${NS}.statComplete`) }} {{ integrity?.complete ?? '-' }}</span>
            <span>{{ t(`${NS}.statIncomplete`) }} {{ integrity?.incomplete ?? '-' }}</span>
            <span>{{ t(`${NS}.statRisky`) }} {{ integrity?.risky ?? '-' }}</span>
          </div>
          <ListTable
            :columns="integrityColumns"
            :data="integrity?.rows ?? []"
            :loading="loading"
            :show-pagination="false"
            row-key="id"
          >
            <template #gaps="{ row }">
              <el-tag v-for="g in row.gaps" :key="g" size="small" type="danger" class="trace-tag">{{ g }}</el-tag>
              <span v-if="!row.gaps.length">-</span>
            </template>
            <template #warnings="{ row }">
              <el-tag v-for="w in row.warnings" :key="w" size="small" type="warning" class="trace-tag">{{ w }}</el-tag>
              <span v-if="!row.warnings.length">-</span>
            </template>
            <template #ok="{ row }">
              <el-tag size="small" :type="row.ok ? 'success' : 'danger'">
                {{ row.ok ? t(`${NS}.ok`) : t(`${NS}.notOk`) }}
              </el-tag>
            </template>
          </ListTable>
        </div>
      </el-tab-pane>
    </el-tabs>
  </div>

  <el-dialog v-model="nodeDialog.visible" :title="nodeDialog.id ? t(`${NS}.editNode`) : t(`${NS}.createNode`)" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.node_type`)" required>
        <el-select v-model="nodeForm.nodeType" style="width: 100%" :disabled="!!nodeDialog.id">
          <el-option :label="t(`${NS}.type.instrument`)" value="instrument" />
          <el-option :label="t(`${NS}.type.org`)" value="org" />
          <el-option :label="t(`${NS}.type.std`)" value="std" />
          <el-option :label="t(`${NS}.type.national`)" value="national" />
        </el-select>
      </el-form-item>
      <el-form-item v-if="nodeForm.nodeType === 'instrument' && !nodeDialog.id" :label="t(`${NS}.field.instrument`)" required>
        <RemoteSelect v-model="nodeForm.instrumentNo" :fetch="fetchInstruments" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.name`)" required><el-input v-model="nodeForm.name" :maxlength="200" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.cnas_no`)"><el-input v-model="nodeForm.cnasNo" :maxlength="60" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.org_type`)"><el-input v-model="nodeForm.orgType" :maxlength="40" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.cert_no`)"><el-input v-model="nodeForm.certNo" :maxlength="100" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.valid_to`)"><el-date-picker v-model="nodeForm.validTo" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="nodeDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="nodeDialog.saving" @click="saveNode">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="edgeDialog.visible" :title="t(`${NS}.createEdge`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.from_node`)" required><RemoteSelect v-model="edgeForm.fromNodeId" :fetch="fetchNodes" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.to_node`)" required><RemoteSelect v-model="edgeForm.toNodeId" :fetch="fetchNodes" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.cert_no`)"><el-input v-model="edgeForm.certNo" :maxlength="100" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.cal_date`)"><el-date-picker v-model="edgeForm.calDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
      <el-form-item :label="t(`${NS}.field.valid_to`)"><el-date-picker v-model="edgeForm.validTo" type="date" value-format="YYYY-MM-DD" style="width: 100%" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="edgeDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="edgeDialog.saving" @click="saveEdge">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="chainDrawer.visible" :title="chainDrawer.title" size="var(--bs-layout-drawer-md)">
    <div v-loading="chainDrawer.loading">
      <el-alert
        v-if="chainDrawer.data"
        :title="chainDrawer.data.complete ? t(`${NS}.chainComplete`) : t(`${NS}.chainIncomplete`)"
        :type="chainDrawer.data.complete ? 'success' : 'warning'"
        :closable="false"
        class="mb8"
      />
      <el-timeline v-if="chainDrawer.data">
        <el-timeline-item
          v-for="(step, idx) in chainDrawer.data.steps"
          :key="step.id"
          :timestamp="`L${idx + 1}`"
          placement="top"
        >
          <div class="chain-step">
            <strong>{{ step.name }}</strong>
            <span class="chain-type">{{ step.nodeTypeText }}</span>
            <div v-if="step.code" class="chain-sub">{{ step.code }}</div>
            <div v-if="step.upEdge" class="chain-sub">
              {{ t(`${NS}.field.cert_no`) }}: {{ step.upEdge.certNo || '-' }} ·
              {{ t(`${NS}.field.valid_to`) }}: {{ step.upEdge.validTo || '-' }}
            </div>
          </div>
        </el-timeline-item>
      </el-timeline>
      <div v-if="chainDrawer.data?.missing.length" class="chain-missing">
        {{ t(`${NS}.missing`) }}: {{ chainDrawer.data.missing.join(', ') }}
      </div>
      <div v-if="chainDrawer.data?.integrity.warnings.length" class="chain-warnings">
        <div v-for="w in chainDrawer.data.integrity.warnings" :key="w">· {{ w }}</div>
      </div>
    </div>
  </el-drawer>
</template>

<style scoped>
.trace-tabs {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.trace-integrity {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.trace-stats {
  display: flex;
  gap: 18px;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}
.trace-tag {
  margin-right: 6px;
}
.mb8 {
  margin-bottom: 8px;
}
.chain-step {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.chain-type {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
}
.chain-sub {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
.chain-missing {
  margin-top: 12px;
  color: var(--bs-color-semantic-danger);
}
.chain-warnings {
  margin-top: 8px;
  color: var(--bs-color-semantic-warning);
  font-size: var(--bs-typography-font-size-sm);
}
</style>
