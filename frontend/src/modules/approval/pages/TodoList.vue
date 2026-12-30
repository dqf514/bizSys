<script setup lang="ts">
/** 流程中心：我的待办 / 我发起的（未读进度角标） / 抄送我的 / 已办。 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import ApprovalTimeline from '@/components/approval/ApprovalTimeline.vue'
import ApprovalActionbar from '@/components/approval/ApprovalActionbar.vue'
import FlowGraphViewer from '@/components/flow/FlowGraphViewer.vue'
import FormRenderer from '@/modules/oa/components/FormRenderer.vue'
import { useListPage } from '@/composables/useListPage'
import { useAiCapabilities } from '@/composables/useAiCapabilities'
import { aiApprovalAssist } from '@/api/ai'
import { useDictOptions } from '@/composables/useDict'
import {
  approvalTaskCounts,
  exportApprovalTasks,
  getInstance,
  getTimeline,
  listApprovalBizTypes,
  listApprovalTasks,
  listCcItems,
  markCcRead,
  urgeInstance,
  type ApprovalTab,
} from '@/api/approval'
import { getOaInstance } from '@/api/oa'
import type {
  ApprovalAssistResult,
  ApprovalInstanceDetail,
  ApprovalTask,
  OaInstanceDetail,
  TimelineRecord,
} from '@/api/types'

defineOptions({ name: 'TodoList' })

type CenterTab = ApprovalTab | 'cc'

const { t, te } = useI18n()
const route = useRoute()
const router = useRouter()

const serverBizTypes = ref<{ value: string; label: string }[]>([])
const serverBizLabelMap = ref<Record<string, string>>({})

const { opts: bizBlockOpts } = useDictOptions('biz_block')
const viewScope = ref<'mine' | 'center'>(typeof route.query.viewScope === 'string' && route.query.viewScope === 'center' ? 'center' : 'mine')

const searchModel = ref<Record<string, any>>({
  q: '',
  bizBlock: typeof route.query.bizBlock === 'string' ? route.query.bizBlock : '',
  // 深链 /approval?bizType=oa（原 OA「与我相关」页并入本筛选）
  bizType: typeof route.query.bizType === 'string' ? route.query.bizType : '',
})

/** 业务类型下拉：与 bizTypeLabel 的映射保持一致 */
const BIZ_TYPE_OPTIONS = [
  'oa',
  'contract',
  'task',
  'report',
  'invoice',
  'purchase_request',
  'purchase_contract',
  'tender_award',
  'sales_quotation',
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'approval.approval.titleField', width: 220 },
  {
    key: 'bizType',
    labelKey: 'approval.approval.bizType',
    type: 'select',
    width: 160,
    options: [
      { label: t('approval.approval.bizTypeAll'), value: '' },
      ...(serverBizTypes.value.length
        ? serverBizTypes.value.map((o) => ({ label: bizTypeLabel(o.value), value: o.value }))
        : BIZ_TYPE_OPTIONS.map((v) => ({ label: bizTypeLabel(v), value: v }))),
    ],
  },
  {
    key: 'bizBlock',
    labelKey: 'approval.approval.bizBlock',
    type: 'select',
    width: 170,
    options: [{ label: t('approval.approval.bizBlockAll'), value: '' }, ...bizBlockOpts.value],
  },
])

/** 把当前筛选同步到地址栏，便于收藏 / 分享深链（保留 tab） */
function syncQuery() {
  const query: Record<string, string> = {}
  if (activeTab.value !== 'todo') query.tab = activeTab.value
  if (searchModel.value.bizType) query.bizType = String(searchModel.value.bizType)
  if (searchModel.value.bizBlock) query.bizBlock = String(searchModel.value.bizBlock)
  if (viewScope.value === 'center') query.viewScope = 'center'
  router.replace({ query })
}

const CENTER_TABS: CenterTab[] = ['todo', 'initiated', 'cc', 'done']
// 支持 /approval?tab=xx 深链（工作台板块「更多」入口）
const initialTab = CENTER_TABS.includes(route.query.tab as CenterTab) ? (route.query.tab as CenterTab) : 'todo'
const activeTab = ref<CenterTab>(initialTab)
const counts = ref<Record<string, number>>({})

const statusTabs = computed<StatusTabItem[]>(() => [
  { value: 'todo', labelKey: 'approval.approval.tabTodo', count: counts.value.todo },
  { value: 'initiated', labelKey: 'approval.approval.tabInitiated', count: counts.value.initiated },
  { value: 'cc', labelKey: 'approval.approval.tabCc', count: counts.value.cc },
  { value: 'done', labelKey: 'approval.approval.tabDone', count: counts.value.done },
])

type Row = Record<string, unknown>

const list = useListPage<Row>({
  fetch: async (params) => {
    if (activeTab.value === 'cc') {
      const data = await listCcItems({
        ...params,
        status: undefined,
        unread: ccUnreadOnly.value ? 1 : 0,
        q: searchModel.value.q || undefined,
        bizType: searchModel.value.bizType || undefined,
        bizBlock: searchModel.value.bizBlock || undefined,
      })
      return { items: data.items as unknown as Row[], total: data.total ?? 0 }
    }
    const data = await listApprovalTasks(
      viewScope.value === 'center' ? 'todo' : (activeTab.value as ApprovalTab),
      {
        ...params,
        status: undefined,
        q: searchModel.value.q || undefined,
        bizType: searchModel.value.bizType || undefined,
        bizBlock: searchModel.value.bizBlock || undefined,
        viewScope: viewScope.value,
      } as Record<string, unknown>,
    )
    return { items: data.items as unknown as Row[], total: data.total ?? 0 }
  },
  defaultStatus: 'todo',
  autoLoad: false,
  onLoaded: () => {
    void refreshTabCounts()
  },
})

const ccUnreadOnly = ref(false)

const baseColumns: ListColumn[] = [
  { prop: 'title', labelKey: 'approval.approval.titleField', minWidth: 220, fixed: 'left', sortable: 'title' },
  { prop: 'bizType', labelKey: 'approval.approval.bizType', width: 100 },
  { prop: 'score', labelKey: 'approval.approval.score', width: 95, slot: 'score' },
  { prop: 'bizBlockLabel', labelKey: 'approval.approval.bizBlock', width: 120 },
  { prop: 'slaLevel', labelKey: 'approval.approval.slaLabel', width: 140, slot: 'slaLevel' },
  { prop: 'rejectReason', labelKey: 'approval.approval.rejectReason', width: 160, showOverflowTooltip: true },
  { prop: 'nodeName', labelKey: 'approval.approval.nodeName', width: 120 },
  { prop: 'status', labelKey: 'approval.approval.status', width: 100, sortable: 'status' },
  { prop: 'initiatorName', labelKey: 'approval.approval.initiatorName', width: 110 },
  { prop: 'assigneeName', labelKey: 'approval.approval.assigneeName', width: 110 },
  { prop: 'createTime', labelKey: 'approval.approval.createTime', width: 160, sortable: 'create_time' },
  { prop: 'actedAt', labelKey: 'approval.approval.actedAt', width: 160, sortable: 'at' },
]

const ccColumns: ListColumn[] = [
  { prop: 'title', labelKey: 'approval.approval.titleField', minWidth: 220, fixed: 'left' },
  { prop: 'bizType', labelKey: 'approval.approval.bizType', width: 100 },
  { prop: 'nodeName', labelKey: 'approval.approval.nodeName', width: 120 },
  { prop: 'instanceStatus', labelKey: 'approval.approval.instanceStatus', width: 100 },
  { prop: 'initiatorName', labelKey: 'approval.approval.initiatorName', width: 110 },
  { prop: 'readAt', labelKey: 'approval.approval.readAt', width: 160 },
  { prop: 'createTime', labelKey: 'approval.approval.createTime', width: 160, sortable: 'create_time' },
]

const columns = computed<ListColumn[]>(() =>
  activeTab.value === 'cc' && viewScope.value !== 'center' ? ccColumns : baseColumns,
)

async function refreshTabCounts() {
  try {
    counts.value =
      viewScope.value === 'mine'
        ? (await approvalTaskCounts(
            searchModel.value.bizType || undefined,
            searchModel.value.bizBlock || undefined,
          )) ?? {}
        : {}
  } catch {
    counts.value = {}
  }
}

watch(viewScope, () => {
  syncQuery()
  list.query.page = 1
  list.refresh()
})

function switchTab(tab: string) {
  activeTab.value = tab as CenterTab
  syncQuery()
  list.query.page = 1
  list.refresh()
}

function toggleUnreadOnly(v: boolean) {
  ccUnreadOnly.value = v
  list.query.page = 1
  list.refresh()
}

// --- 催办（0.62.0，FB202612170001 §2.5）：「我发起的」页签里审批中的实例可催办 ---

const urgeLoading = ref(false)

function rowActions(row: Row): ActionItem[] {
  const acts: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  if (viewScope.value === 'center') return acts
  // initiated 页签的 status 就是实例状态（running 才可催；服务端再校验发起人身份）
  if (activeTab.value === 'initiated' && row.status === 'running') {
    acts.push({
      key: 'urge',
      tip: 'approval.approval.urge',
      icon: 'Bell',
      confirm: 'approval.approval.urgeConfirm',
      loading: urgeLoading.value,
    })
  }
  return acts
}

function onActionBarSelect(key: string, row: Row) {
  if (key === 'urge') void onUrge(row)
  else void openDetail(row)
}

async function onUrge(row: Row) {
  urgeLoading.value = true
  try {
    const data = await urgeInstance(Number(row.instanceId))
    ElMessage.success(t('approval.approval.urgeSuccess', { count: data.urged }))
  } catch {
    /* http layer already notified */
  } finally {
    urgeLoading.value = false
  }
}

// --- 实例详情抽屉 ---

const drawerVisible = ref(false)
const current = ref<Row | null>(null)
const detail = ref<ApprovalInstanceDetail | null>(null)
const records = ref<TimelineRecord[]>([])
const detailLoading = ref(false)
// OA 单据额外回显表单（字段权限按当前待办节点掩码），原「与我相关」页的能力并入此处
const oaDetail = ref<OaInstanceDetail | null>(null)
const editableData = ref<Record<string, unknown>>({})
const rendererRef = ref<InstanceType<typeof FormRenderer> | null>(null)

async function openDetail(row: Row) {
  current.value = row
  detail.value = null
  records.value = []
  assistResult.value = null
  oaDetail.value = null
  drawerVisible.value = true
  detailLoading.value = true
  try {
    const inst = await getInstance(Number(row.instanceId))
    detail.value = inst
    records.value = inst.timeline ?? []
  } catch {
    try {
      const tl = await getTimeline(String(row.bizType), Number(row.bizId))
      records.value = tl.records ?? []
    } catch {
      records.value = []
    }
  } finally {
    detailLoading.value = false
  }
  if (row.bizType === 'oa' && row.bizId) {
    try {
      oaDetail.value = await getOaInstance(Number(row.bizId))
      editableData.value = JSON.parse(JSON.stringify(oaDetail.value.formData)) as Record<string, unknown>
    } catch {
      oaDetail.value = null
    }
  }
  // 抄送条目打开即标记已读
  if (activeTab.value === 'cc' && row.id && !row.readAt) {
    try {
      await markCcRead(Number(row.id))
      row.readAt = '1'
      void refreshTabCounts()
    } catch {
      /* http notifies */
    }
  }
}

/** 快照字段名 → i18n 标签：先查各模块既有键，未命中再机械转可读英文 */
const SNAPSHOT_LABEL_PREFIXES = [
  'approval.approval.snapshotField',
  'contract.contract',
  'task.task',
  'report.report',
  'finance.settlement',
]

function snapshotLabel(key: string) {
  for (const prefix of SNAPSHOT_LABEL_PREFIXES) {
    const tk = `${prefix}.${key}`
    const tr = t(tk)
    if (typeof tr === 'string' && tr !== tk) return tr
  }
  const words = key
    .replace(/_/g, ' ')
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

function snapshotValue(v: unknown, key = ''): string {
  if (v === null || v === undefined || v === '') return '-'
  if (typeof v === 'object') return JSON.stringify(v, null, 2)
  const s = String(v)
  if (/status/i.test(key) && /^[a-z_]+$/.test(s)) {
    for (const tk of [`report.report.status.${s}`, `common.status.${s}`]) {
      const tr = t(tk)
      if (typeof tr === 'string' && tr !== tk) return tr
    }
  }
  return s
}

/**
 * FB202612170001 §3.6/§四.9：业务快照不展示裸内部 ID（「客户: 61」既不可读也不该暴露）。
 * 各域快照都同时带 `*Name` / `*No` 展示字段，纯数字的 `*Id` 键直接过滤；
 * 非数字值（如字符串编码）不在此列，保持原样。
 */
function snapshotEntries(snapshot: Record<string, unknown>): Array<[string, unknown]> {
  return Object.entries(snapshot).filter(
    ([k, v]) => !(typeof v === 'number' && Number.isInteger(v) && v > 0 && /Id$/i.test(k)),
  )
}

function onDone() {
  drawerVisible.value = false
  list.refresh()
  void refreshTabCounts()
}

function bizTypeLabel(bt: string) {
  const dictKey = `approval.approval.bizTypes.${bt}`
  if (te(dictKey)) return t(dictKey)
  if (bt === 'contract') return t('approval.approval.bizContract')
  if (bt === 'task') return t('approval.approval.bizTask')
  if (bt === 'report') return t('approval.approval.bizReport')
  if (bt === 'invoice') return t('approval.approval.bizInvoice')
  if (bt === 'oa') return t('approval.approval.bizOa')
  if (bt === 'purchase_request') return t('approval.approval.bizPurchaseRequest')
  if (bt === 'purchase_contract') return t('approval.approval.bizPurchaseContract')
  if (bt === 'tender_award') return t('approval.approval.bizTenderAward')
  if (bt === 'sales_quotation') return t('approval.approval.bizSalesQuotation')
  return serverBizLabelMap.value[bt] || bt
}

async function loadBizTypes() {
  try {
    const items = await listApprovalBizTypes()
    serverBizTypes.value = items
    serverBizLabelMap.value = Object.fromEntries(items.map((x) => [x.value, x.label]))
  } catch {
    /* 接口不可用时回落本地 9 项兜底 */
  }
}

const canAct = computed(
  () => viewScope.value !== 'center' && activeTab.value === 'todo' && current.value?.status === 'pending',
)
const canWithdraw = computed(() => activeTab.value === 'initiated' && current.value?.status === 'running')
/** 当前待办节点允许编辑表单字段时，审批动作才带上表单数据 */
const canEditForm = computed(
  () => canAct.value && Object.values(oaDetail.value?.fieldPermissions ?? {}).some((p) => p === 'editable'),
)

async function validateForm(): Promise<boolean> {
  return (await rendererRef.value?.validate()) ?? true
}

// --- AI 审批助手（建议 → 人工引用修改 → 随审批动作提交，不自动落库） ---

const aiCaps = useAiCapabilities()
const assistLoading = ref(false)
const assistResult = ref<ApprovalAssistResult | null>(null)
const actionbarRef = ref<InstanceType<typeof ApprovalActionbar> | null>(null)
const assistOn = computed(() => aiCaps.featureOn('approval_assist'))

const RISK_TAG: Record<string, 'danger' | 'warning' | 'info'> = {
  high: 'danger',
  mid: 'warning',
  low: 'info',
}

async function runAssist() {
  if (!current.value?.instanceId) return
  assistLoading.value = true
  try {
    assistResult.value = await aiApprovalAssist(Number(current.value.instanceId))
  } catch {
    /* http notifies */
  } finally {
    assistLoading.value = false
  }
}

function useOpinion() {
  const opinion = assistResult.value?.opinion
  if (!opinion) return
  actionbarRef.value?.setComment(opinion)
  ElMessage.success(t('ai.approvalAssist.opinionUsed'))
}

/**
 * 深链 `/approval?instanceId=<id>`（0.43.0 工作台「我今天要做的」点审批待办）：
 * 拉回那一条待办并直接开详情抽屉。服务端 `GET /approval/tasks?instanceId=` **只对 todo
 * 页签生效且仍限定 `assignee_id = 我`** —— 别人的实例查不到，此时静默不开抽屉（不报错）。
 */
async function openDeepLinkedTodo() {
  const raw = route.query.instanceId
  const instanceId = Number(typeof raw === 'string' ? raw : Array.isArray(raw) ? raw[0] : 0)
  if (!Number.isInteger(instanceId) || instanceId <= 0) return
  try {
    const data = await listApprovalTasks('todo', { page: 1, size: 1, instanceId })
    const row = data.items?.[0] as unknown as Row | undefined
    if (row) await openDetail(row)
  } catch {
    /* http notifies */
  }
}

onMounted(() => {
  void loadBizTypes()
  list.refresh()
  void refreshTabCounts()
  void aiCaps.ensureLoaded()
  void openDeepLinkedTodo()
})
</script>

<template>
  <ListPage :title="t('approval.approval.title')" :loading="list.loading.value">
    <template #actions>
      <el-radio-group v-model="viewScope" class="view-scope-switch">
        <el-radio-button value="mine">{{ t('approval.approval.viewMine') }}</el-radio-button>
        <el-radio-button value="center">{{ t('approval.approval.viewCenter') }}</el-radio-button>
      </el-radio-group>
      <el-switch
        v-if="activeTab === 'cc'"
        :model-value="ccUnreadOnly"
        :active-text="t('approval.approval.unreadOnly')"
        @update:model-value="toggleUnreadOnly(Boolean($event))"
      />
      <ExportButton
        v-if="activeTab !== 'cc'"
        v-permission="'approval:view'"
        :export-fn="
          () =>
            exportApprovalTasks(
              activeTab as ApprovalTab,
              searchModel.q || undefined,
              searchModel.bizType || undefined,
              searchModel.bizBlock || undefined,
            )
        "
      />
      <el-button @click="list.refresh(); refreshTabCounts()">{{ t('common.action.refresh') }}</el-button>
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="syncQuery(); list.search()"
        @reset="searchModel = { q: '', bizType: '', bizBlock: '' }; syncQuery(); list.reset()"
      />
    </template>

    <template v-if="viewScope === 'mine'" #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="activeTab"
        @update:model-value="switchTab"
      />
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
        <template #bizType="{ row }">{{ bizTypeLabel(String(row.bizType)) }}</template>
        <template #slaLevel="{ row }">
          <template v-if="row.pendingHours !== null && row.pendingHours !== undefined">
            <el-tag size="small" effect="light" :type="row.slaLevel === 'overdue' ? 'danger' : row.slaLevel === 'warn' ? 'warning' : 'success'">
              {{ t(`approval.approval.slaLevel.${row.slaLevel || 'normal'}`) }} · {{ row.pendingHours }}h
            </el-tag>
          </template>
          <span v-else>-</span>
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="approval.approval.status" />
        </template>
        <template #instanceStatus="{ row }">
          <StatusTag :status="String(row.instanceStatus)" i18n-prefix="approval.approval.status" />
        </template>
        <template #title="{ row }">
          <el-button link type="primary" @click="openDetail(row)">{{ row.title }}</el-button>
          <el-badge
            v-if="activeTab === 'initiated' && Number(row.unreadCount) > 0"
            :value="Number(row.unreadCount)"
            :max="99"
            class="unread-badge"
          />
          <el-tag v-if="activeTab === 'initiated' && row.bizDeleted" type="info" size="small" effect="plain">
            {{ t('approval.approval.bizDeleted') }}
          </el-tag>
          <el-tag v-if="activeTab === 'cc' && !row.readAt" type="danger" size="small" effect="plain">
            {{ t('approval.approval.ccUnread') }}
          </el-tag>
        </template>
        <template #readAt="{ row }">
          {{ row.readAt ? row.readAt : t('approval.approval.ccUnread') }}
        </template>
        <template #score="{ row }">
          <el-tag v-if="row.score !== null && row.score !== undefined" type="primary" size="small" effect="plain">
            {{ row.score }}
          </el-tag>
          <span v-else>-</span>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="90" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k: string) => onActionBarSelect(k, row)" />
            </template>
          </el-table-column>
        </template>
        <!-- 移动端卡片降级：表格的「操作」列在卡片里没有对应位置，补到卡片底部 -->
        <template #cardFooter="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(k: string) => onActionBarSelect(k, row)" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-drawer
    v-model="drawerVisible"
    :title="t('approval.approval.detail')"
    :size="oaDetail ? 'var(--bs-layout-drawer-md)' : 'var(--bs-layout-drawer-sm)'"
  >
    <div v-if="current" class="drawer-body" v-loading="detailLoading">
      <el-descriptions :column="1" border>
        <el-descriptions-item :label="t('approval.approval.titleField')">{{ current.title }}</el-descriptions-item>
        <el-descriptions-item :label="t('approval.approval.bizType')">
          {{ bizTypeLabel(String(current.bizType)) }}
        </el-descriptions-item>
        <el-descriptions-item v-if="current.bizBlockLabel" :label="t('approval.approval.bizBlock')">
          {{ current.bizBlockLabel }}
        </el-descriptions-item>
        <el-descriptions-item v-if="current.rejectReason" :label="t('approval.approval.rejectReason')">
          {{ current.rejectReason }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('approval.approval.nodeName')">{{ current.nodeName }}</el-descriptions-item>
        <el-descriptions-item :label="t('approval.approval.initiatorName')">{{ current.initiatorName }}</el-descriptions-item>
        <el-descriptions-item :label="t('approval.approval.comment')">{{ current.comment || '-' }}</el-descriptions-item>
      </el-descriptions>

      <template v-if="oaDetail">
        <div class="section-title">{{ t('oa.my.formData') }}</div>
        <FormRenderer
          ref="rendererRef"
          v-model="editableData"
          :fields="oaDetail.schema?.fields ?? []"
          :sections="oaDetail.schema?.sections ?? []"
          :disabled="!canEditForm"
          :field-node-required="oaDetail.fieldNodeRequired ?? {}"
          :field-must-modify="oaDetail.fieldMustModify ?? {}"
        />
      </template>

      <template v-if="detail?.processGraph?.nodes?.length">
        <div class="section-title">{{ t('approval.approval.flowGraph') }}</div>
        <FlowGraphViewer :graph="detail.processGraph" :current-seqs="detail.currentNodeIds ?? []" />
      </template>

      <div class="section-title">{{ t('approval.approval.timeline') }}</div>
      <ApprovalTimeline :records="records" :loading="detailLoading" />

      <template v-if="detail?.snapshot && !oaDetail && Object.keys(detail.snapshot).length">
        <div class="section-title">{{ t('approval.approval.formSnapshot') }}</div>
        <el-descriptions :column="1" border>
          <el-descriptions-item
            v-for="([k, v], i) in snapshotEntries(detail.snapshot)"
            :key="`${i}-${k}`"
            :label="snapshotLabel(String(k))"
          >
            <pre v-if="typeof v === 'object' && v !== null" class="snapshot-json">{{ snapshotValue(v, String(k)) }}</pre>
            <template v-else>{{ snapshotValue(v, String(k)) }}</template>
          </el-descriptions-item>
        </el-descriptions>
      </template>

      <template v-if="assistOn">
        <div class="section-title assist-head">
          <span>{{ t('ai.approvalAssist.title') }}</span>
          <el-button size="small" type="primary" plain :loading="assistLoading" @click="runAssist">
            {{ assistResult ? t('ai.approvalAssist.regenerate') : t('ai.approvalAssist.generate') }}
          </el-button>
        </div>
        <template v-if="assistResult">
          <el-alert type="info" :closable="false" :title="t('ai.common.aiDraftTip')" />
          <template v-if="assistResult.summary">
            <div class="assist-sub">{{ t('ai.approvalAssist.summary') }}</div>
            <p class="assist-text">{{ assistResult.summary }}</p>
          </template>
          <template v-if="assistResult.highlights.length">
            <div class="assist-sub">{{ t('ai.approvalAssist.highlights') }}</div>
            <ul class="assist-list">
              <li v-for="(h, i) in assistResult.highlights" :key="i">{{ h }}</li>
            </ul>
          </template>
          <template v-if="assistResult.customerHistory">
            <div class="assist-sub">{{ t('ai.approvalAssist.history') }}</div>
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item :label="t('ai.approvalAssist.historyCount')">
                {{ assistResult.customerHistory.contractCount }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('ai.approvalAssist.historyAvg')">
                {{ assistResult.customerHistory.avgAmount ?? '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('ai.approvalAssist.historyDeviation')">
                {{ assistResult.customerHistory.deviationPercent != null ? `${assistResult.customerHistory.deviationPercent}%` : '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('ai.approvalAssist.historyRecent')">
                {{ assistResult.customerHistory.recentSimilarCount }}
              </el-descriptions-item>
              <el-descriptions-item v-if="assistResult.customerHistory.paidTotal != null" :label="t('ai.approvalAssist.historyPaid')">
                {{ assistResult.customerHistory.paidTotal }}
              </el-descriptions-item>
            </el-descriptions>
          </template>
          <div class="assist-sub">{{ t('ai.approvalAssist.risks') }}</div>
          <ul v-if="assistResult.risks.length" class="assist-list">
            <li v-for="(r, i) in assistResult.risks" :key="i">
              <el-tag :type="RISK_TAG[r.level] ?? 'info'" size="small" class="risk-tag">
                {{ t(`ai.contractRisk.level${r.level === 'high' ? 'High' : r.level === 'mid' ? 'Mid' : 'Low'}`) }}
              </el-tag>
              {{ r.text }}
            </li>
          </ul>
          <p v-else class="assist-text assist-muted">{{ t('ai.approvalAssist.noRisks') }}</p>
          <template v-if="assistResult.opinion">
            <div class="assist-sub">{{ t('ai.approvalAssist.opinion') }}</div>
            <p class="assist-text assist-opinion">{{ assistResult.opinion }}</p>
            <el-button v-if="canAct" size="small" type="primary" @click="useOpinion">
              {{ t('ai.approvalAssist.useOpinion') }}
            </el-button>
          </template>
        </template>
      </template>

    </div>
    <template v-if="current && (canAct || canWithdraw)" #footer>
      <div class="drawer-action-footer">
        <ApprovalActionbar
          ref="actionbarRef"
          :task="current as unknown as ApprovalTask"
          :can-act="canAct"
          :can-withdraw="canWithdraw"
          :form-data="canEditForm ? editableData : undefined"
          :validate-form="validateForm"
          @done="onDone"
        />
      </div>
    </template>
  </el-drawer>
</template>

<style scoped>
.drawer-action-footer {
  width: 100%;
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.section-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.snapshot-json {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-size: var(--bs-typography-font-size-xs);
}

.unread-badge {
  margin-left: var(--bs-space-2);
  vertical-align: super;
}

.assist-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.assist-sub {
  font-weight: 600;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  margin-top: var(--bs-space-1);
}

.assist-text {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
}

.assist-muted {
  color: var(--bs-color-fg-muted);
}

.assist-opinion {
  padding: var(--bs-space-2);
  background: var(--bs-color-bg-muted, var(--bs-color-bg-surface));
  border-radius: var(--bs-radius-md);
}

.assist-list {
  margin: 0;
  padding-left: var(--bs-space-4);
}

.risk-tag {
  margin-right: var(--bs-space-1);
}
</style>
