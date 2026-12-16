<script setup lang="ts">
/** OA 流程处理（管理侧）：全量单据检索（关键字/状态/滞留天数）+ 详情回显 / 强制结束 / 改派审批人 / 拉回节点。 */
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import ApprovalTimeline from '@/components/approval/ApprovalTimeline.vue'
import FlowGraphViewer from '@/components/flow/FlowGraphViewer.vue'
import FormRenderer from '@/modules/oa/components/FormRenderer.vue'
import { useListPage } from '@/composables/useListPage'
import {
  aiOaAnomaly,
  getOaInstance,
  listOaAdminInstances,
  oaAdminInstanceCounts,
  reassignOaInstance,
  restartOaInstance,
  terminateOaInstance,
  urgeOaInstance,
  type OaAnomalyResult,
} from '@/api/oa'
import { getInstance } from '@/api/approval'
import { listUsers } from '@/api/admin'
import { useAiCapabilities } from '@/composables/useAiCapabilities'
import type { AdminUser, FlowGraphData, OaInstanceDetail, OaInstanceItem } from '@/api/types'

defineOptions({ name: 'AdminInstances' })

const { t } = useI18n()

const searchModel = ref<Record<string, any>>({ q: '', stuckDays: undefined })
const searchFields: SearchField[] = [
  // 关键词字段必须是 `q`（后端 `admin_instances` 已改用 `apply_list_filters`，参数名统一为 q；
  // 旧名 `keyword` 仅由 router 兼容转发，前端跟上口径）
  { key: 'q', labelKey: 'oa.handle.keyword', width: 220 },
  { key: 'stuckDays', labelKey: 'oa.handle.stuckDays', width: 140 },
]

const activeStatus = ref('all')
const counts = ref<Record<string, number>>({})
const statusTabs = computed<StatusTabItem[]>(() => [
  { value: 'all', labelKey: 'common.action.all', count: counts.value.all ?? 0 },
  { value: 'running', label: t('oa.status.running'), count: counts.value.running ?? 0 },
  { value: 'approved', label: t('oa.status.approved'), count: counts.value.approved ?? 0 },
  { value: 'rejected', label: t('oa.status.rejected'), count: counts.value.rejected ?? 0 },
  { value: 'withdrawn', label: t('oa.status.withdrawn'), count: counts.value.withdrawn ?? 0 },
  { value: 'terminated', label: t('oa.status.terminated'), count: counts.value.terminated ?? 0 },
])

async function loadCounts() {
  try {
    counts.value = (await oaAdminInstanceCounts()) ?? {}
  } catch {
    /* counts optional */
  }
}

const list = useListPage<OaInstanceItem>({
  fetch: async (params) => {
    const data = await listOaAdminInstances({
      ...params,
      status: activeStatus.value === 'all' ? '' : activeStatus.value,
      q: searchModel.value.q || undefined,
      stuckDays: Number(searchModel.value.stuckDays) > 0 ? Number(searchModel.value.stuckDays) : undefined,
    })
    return { items: data.items, total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

const columns: ListColumn[] = [
  { prop: 'displayNo', labelKey: 'oa.my.displayNo', width: 150, fixed: 'left', sortable: 'display_no' },
  { prop: 'formName', labelKey: 'oa.my.formName', minWidth: 120, sortable: 'form_name' },
  { prop: 'applicantName', labelKey: 'approval.approval.initiatorName', width: 100, sortable: 'applicant_name' },
  { prop: 'status', labelKey: 'oa.my.status', width: 96, sortable: 'status' },
  { prop: 'pendingNames', labelKey: 'oa.my.pendingNames', minWidth: 120 },
  { prop: 'createTime', labelKey: 'oa.my.createTime', width: 165, sortable: 'create_time' },
  { prop: 'finishedAt', labelKey: 'oa.my.finishedAt', width: 165, sortable: 'finished_at' },
]

/** 详情对**所有行**开放（FB202612150016 #16③：此前操作列对非流转中单据显示「-」，管理员看不到流转详情）；干预动作仍仅限流转中且有流程实例。 */
function rowActions(row: OaInstanceItem): ActionItem[] {
  const actions: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail', icon: 'View' }]
  if (canIntervene(row)) {
    actions.push(
      { key: 'reassign', tip: 'oa.handle.reassign', icon: 'Position', disabled: !row.pendingTasks?.length },
      { key: 'restart', tip: 'oa.handle.restart', icon: 'RefreshLeft' },
      { key: 'terminate', tip: 'oa.handle.terminate', icon: 'CircleClose', danger: true },
    )
  }
  if (anomalyOn.value && canIntervene(row)) {
    actions.unshift({ key: 'aiAnomaly', tip: 'oa.handle.aiAnomaly', icon: 'MagicStick', disabled: !row.pendingTasks?.length })
  }
  return actions
}

function onRowAction(key: string, row: OaInstanceItem) {
  if (key === 'detail') void openDetail(row)
  else if (key === 'terminate') void doTerminate(row)
  else if (key === 'reassign') void openReassign(row)
  else if (key === 'restart') openRestart(row)
  else if (key === 'aiAnomaly') void openAnomaly(row)
}

/* ---------- 详情抽屉（与「我的申请」同模式：表单只读回显 + 流程图 + 时间线） ---------- */
const drawerVisible = ref(false)
const detail = ref<OaInstanceDetail | null>(null)
const processGraph = ref<FlowGraphData | null>(null)
const currentSeqs = ref<number[]>([])
const detailLoading = ref(false)

async function openDetail(row: OaInstanceItem) {
  detail.value = null
  processGraph.value = null
  currentSeqs.value = []
  drawerVisible.value = true
  detailLoading.value = true
  try {
    // GET /oa/instances/{id} 仅要求登录；_can_view 对 oa:admin:handle / super 放行
    detail.value = await getOaInstance(row.id)
    if (detail.value.flowInstanceId) {
      try {
        const inst = await getInstance(detail.value.flowInstanceId)
        processGraph.value = inst.processGraph ?? null
        currentSeqs.value = inst.currentNodeIds ?? []
      } catch {
        processGraph.value = null
      }
    }
  } catch {
    /* http notifies */
  } finally {
    detailLoading.value = false
  }
}

function switchStatus(v: string) {
  activeStatus.value = v
  list.query.page = 1
  list.refresh()
}

/* ---------- 强制结束 ---------- */
async function doTerminate(row: OaInstanceItem) {
  let comment = ''
  try {
    const r = await ElMessageBox.prompt(t('oa.handle.terminatePrompt'), t('oa.handle.terminateTitle'), {
      inputPlaceholder: t('oa.handle.comment'),
      inputValidator: (v: string) => Boolean(v?.trim()) || t('oa.handle.comment'),
    })
    comment = r.value.trim()
  } catch {
    return
  }
  try {
    await terminateOaInstance(row.id, comment)
    ElMessage.success(t('oa.handle.terminateDone'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}

/* ---------- 改派 ---------- */
const reassignVisible = ref(false)
const reassignRow = ref<OaInstanceItem | null>(null)
const reassignTaskId = ref<number | null>(null)
const reassignUserId = ref<number | null>(null)
const reassignComment = ref('')
const reassignLoading = ref(false)
const userOptions = ref<AdminUser[]>([])

async function openReassign(row: OaInstanceItem) {
  reassignRow.value = row
  reassignTaskId.value = row.pendingTasks[0]?.id ?? null
  reassignUserId.value = null
  reassignComment.value = ''
  reassignVisible.value = true
  if (!userOptions.value.length) {
    try {
      const data = await listUsers({ page: 1, size: 200, status: 'enabled' })
      userOptions.value = data.items
    } catch {
      /* http notifies */
    }
  }
}

async function doReassign() {
  if (!reassignRow.value || !reassignTaskId.value || !reassignUserId.value) return
  reassignLoading.value = true
  try {
    await reassignOaInstance(reassignRow.value.id, reassignTaskId.value, reassignUserId.value, reassignComment.value)
    ElMessage.success(t('oa.handle.reassignDone'))
    reassignVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    reassignLoading.value = false
  }
}

/* ---------- 拉回节点 ---------- */
const restartVisible = ref(false)
const restartRow = ref<OaInstanceItem | null>(null)
const restartSeq = ref(1)
const restartComment = ref('')
const restartLoading = ref(false)

function openRestart(row: OaInstanceItem) {
  restartRow.value = row
  restartSeq.value = 1
  restartComment.value = ''
  restartVisible.value = true
}

async function doRestart() {
  if (!restartRow.value) return
  restartLoading.value = true
  try {
    await restartOaInstance(restartRow.value.id, restartSeq.value, restartComment.value)
    ElMessage.success(t('oa.handle.restartDone'))
    restartVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    restartLoading.value = false
  }
}

const canIntervene = (row: OaInstanceItem) => row.status === 'running' && row.flowInstanceId > 0

/* ---------- AI 异常分析 + 催办（分析不落库；催办人工点击才发送） ---------- */
const aiCaps = useAiCapabilities()
const anomalyOn = computed(() => aiCaps.featureOn('flow_anomaly'))
const anomalyVisible = ref(false)
const anomalyLoading = ref(false)
const anomalyRow = ref<OaInstanceItem | null>(null)
const anomalyResult = ref<OaAnomalyResult | null>(null)
const urgeLoading = ref(false)

const SUG_TAG: Record<string, 'warning' | 'primary' | 'danger' | 'info'> = {
  urge: 'warning',
  transfer: 'primary',
  restart: 'danger',
  other: 'info',
}
const SUG_LABEL: Record<string, string> = {
  urge: 'oa.handle.sugUrge',
  transfer: 'oa.handle.sugTransfer',
  restart: 'oa.handle.sugRestart',
  other: 'oa.handle.sugOther',
}

async function openAnomaly(row: OaInstanceItem) {
  anomalyRow.value = row
  anomalyResult.value = null
  anomalyVisible.value = true
  anomalyLoading.value = true
  try {
    anomalyResult.value = await aiOaAnomaly(row.id)
  } catch {
    /* http notifies */
  } finally {
    anomalyLoading.value = false
  }
}

async function doUrge() {
  if (!anomalyRow.value) return
  urgeLoading.value = true
  try {
    const r = await urgeOaInstance(anomalyRow.value.id)
    ElMessage.success(t('oa.handle.urgeDone', { count: r.urged }))
  } catch {
    /* http notifies */
  } finally {
    urgeLoading.value = false
  }
}

onMounted(() => {
  void aiCaps.ensureLoaded()
  void loadCounts()
  list.refresh()
})
</script>

<template>
  <ListPage :title="t('oa.handle.title')" :loading="list.loading.value">
    <template #actions>
      <el-button @click="list.refresh()">{{ t('common.action.refresh') }}</el-button>
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="list.search()"
        @reset="searchModel = { q: '', stuckDays: undefined }; list.reset()"
      />
    </template>

    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="activeStatus" @update:model-value="switchStatus" />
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
        <template #displayNo="{ row }">
          <el-button link type="primary" @click="openDetail(row as OaInstanceItem)">{{ row.displayNo }}</el-button>
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="oa.status" />
        </template>
        <template #pendingNames="{ row }">{{ row.pendingNames || '-' }}</template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="150" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar
                :actions="rowActions(row as OaInstanceItem)"
                @select="(k) => onRowAction(k, row as OaInstanceItem)"
              />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 详情抽屉（FB202612150016 #16③）：管理员可查看任意单据的表单回显 / 流程图 / 时间线 -->
  <el-drawer v-model="drawerVisible" :title="detail ? `${detail.displayNo} ${detail.formName}` : ''" size="var(--bs-layout-drawer-md)">
    <div v-if="detail" class="drawer-body" v-loading="detailLoading">
      <el-descriptions :column="2" border>
        <el-descriptions-item :label="t('oa.my.displayNo')">{{ detail.displayNo }}</el-descriptions-item>
        <el-descriptions-item :label="t('oa.my.status')">
          <StatusTag :status="detail.status" i18n-prefix="oa.status" />
        </el-descriptions-item>
        <el-descriptions-item :label="t('oa.my.createTime')">{{ detail.createTime }}</el-descriptions-item>
        <el-descriptions-item :label="t('oa.my.pendingNames')">{{ detail.pendingNames || '-' }}</el-descriptions-item>
      </el-descriptions>

      <div class="section-title">{{ t('oa.my.formData') }}</div>
      <FormRenderer :fields="detail.schema?.fields ?? []" :sections="detail.schema?.sections ?? []" :model-value="detail.formData" disabled />

      <template v-if="processGraph?.nodes?.length">
        <div class="section-title">{{ t('approval.approval.flowGraph') }}</div>
        <FlowGraphViewer :graph="processGraph" :current-seqs="currentSeqs" />
      </template>

      <div class="section-title">{{ t('approval.approval.timeline') }}</div>
      <ApprovalTimeline :records="detail.timeline" :loading="detailLoading" />
    </div>
  </el-drawer>

  <el-dialog v-model="anomalyVisible" :title="t('oa.handle.aiAnomalyTitle')" width="var(--bs-layout-dialog-md)" v-loading="anomalyLoading">
    <template v-if="anomalyResult">
      <div class="anomaly-section">
        <div class="anomaly-label">{{ t('oa.handle.stuckNode') }}{{ t('common.format.colon') }}{{ anomalyResult.stuck.nodeName || '-' }}</div>
        <div class="anomaly-pending">
          <el-tag v-for="p in anomalyResult.stuck.pending" :key="p.assigneeId" size="small" class="node-tag">
            {{ p.assigneeName }}{{ t('common.format.parenOpen') }}{{ t('oa.handle.stuckHours', { hours: p.hours }) }}{{ t('common.format.parenClose') }}
          </el-tag>
        </div>
      </div>
      <div class="anomaly-section">
        <div class="anomaly-label">{{ t('oa.handle.signalTitle') }}</div>
        <ul v-if="anomalyResult.signals.length" class="anomaly-list">
          <li v-for="(s, i) in anomalyResult.signals" :key="i">{{ s }}</li>
        </ul>
        <div v-else class="anomaly-muted">{{ t('oa.handle.noSignal') }}</div>
      </div>
      <div v-if="anomalyResult.analysis" class="anomaly-section">
        <div class="anomaly-label">{{ t('oa.handle.analysisTitle') }}</div>
        <el-alert type="warning" :closable="false" :title="anomalyResult.analysis" />
      </div>
      <div v-if="anomalyResult.suggestions.length" class="anomaly-section">
        <div class="anomaly-label">{{ t('oa.handle.suggestionTitle') }}</div>
        <div v-for="(s, i) in anomalyResult.suggestions" :key="i" class="anomaly-sug">
          <el-tag size="small" :type="SUG_TAG[s.type] ?? 'info'">{{ t(SUG_LABEL[s.type] ?? 'oa.handle.sugOther') }}</el-tag>
          <span>{{ s.text }}</span>
          <span v-if="s.userName" class="anomaly-muted">→ {{ s.userName }}</span>
        </div>
      </div>
    </template>
    <template #footer>
      <el-button @click="anomalyVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="warning" plain :loading="urgeLoading" @click="doUrge">
        {{ t('oa.handle.urgeSend') }}
      </el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="reassignVisible" :title="t('oa.handle.reassignTitle')" width="var(--bs-layout-dialog-xs)">
    <el-form label-width="110px">
      <el-form-item :label="t('oa.handle.reassignTask')">
        <el-select v-model="reassignTaskId" style="width: 100%">
          <el-option
            v-for="tk in reassignRow?.pendingTasks ?? []"
            :key="tk.id"
            :value="tk.id"
            :label="`${tk.nodeName} / ${tk.assigneeName}`"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('oa.handle.reassignTo')">
        <el-select v-model="reassignUserId" filterable style="width: 100%">
          <el-option v-for="u in userOptions" :key="u.id" :value="u.id" :label="`${u.name || u.username} (${u.username})`" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('oa.handle.comment')">
        <el-input v-model="reassignComment" type="textarea" :rows="2" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="reassignVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="reassignLoading" :disabled="!reassignTaskId || !reassignUserId" @click="doReassign">
        {{ t('common.action.confirm') }}
      </el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="restartVisible" :title="t('oa.handle.restartTitle')" width="var(--bs-layout-dialog-xs)">
    <el-form label-width="110px">
      <el-form-item :label="t('oa.handle.restartSeq')">
        <el-input-number v-model="restartSeq" :min="1" :max="99" />
      </el-form-item>
      <el-form-item :label="t('oa.handle.comment')">
        <el-input v-model="restartComment" type="textarea" :rows="2" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="restartVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="restartLoading" @click="doRestart">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.drawer-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.section-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.anomaly-section {
  margin-bottom: var(--bs-space-3);
}

.anomaly-label {
  font-weight: 600;
  color: var(--bs-color-fg-default);
  margin-bottom: var(--bs-space-1);
}

.anomaly-list {
  margin: 0;
  padding-left: var(--bs-space-4);
  color: var(--bs-color-fg-default);
}

.anomaly-muted {
  color: var(--bs-color-fg-muted);
}

.anomaly-sug {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-1);
}

.node-tag {
  margin: 2px 4px 2px 0;
}
</style>
