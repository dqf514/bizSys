<script setup lang="ts">
/**
 * B8 作业申请流程：作业许可申请（叉车 / 吊装 / 高处 / 动火）。
 * 列表（状态页签 + 检索）→ 页内发起（选类型卡片 / 左表单 + 右可折叠审批链与最近同类申请）→ 详情抽屉 → 撤销。
 * 单据落在 OA 域（oa_instance，category=work_apply），模板与流程均由 OA 设计器/审批引擎驱动。
 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, resolveComponent, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, ArrowUp, Expand, Fold, Refresh } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import BackButton from '@/components/common/BackButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import ApprovalTimeline from '@/components/approval/ApprovalTimeline.vue'
import FormRenderer from '@/modules/oa/components/FormRenderer.vue'
import { useListPage } from '@/composables/useListPage'
import { useFlowCapability } from '@/composables/useFlowCapability'
import { useAuthStore } from '@/stores/auth'
import {
  cancelWorkApply,
  createWorkApply,
  getWorkApply,
  listWorkApplies,
  workApplyCatalog,
  workApplyCounts,
  type WorkApply,
  type WorkApplyCatalogItem,
  type WorkApplyDetail,
} from '@/api/oa'
import { previewFlow } from '@/api/approval'
import type { ApprovalAction, FlowPreviewNode, TimelineRecord } from '@/api/types'

defineOptions({ name: 'WorkApplyList' })

const { t } = useI18n()
/** F5：OA（作业申请）审批流程总开关（关闭时只留「保存草稿」，否则点下去撞 70006） */
const { flowEnabled } = useFlowCapability()
const auth = useAuthStore()

/* ---------- 模板目录（4 类作业许可） ---------- */
const catalog = ref<WorkApplyCatalogItem[]>([])

function typeName(item: WorkApplyCatalogItem) {
  const short = item.key.replace(/^work_apply_/, '')
  return t(`oa.workApply.types.${short}`, item.name)
}

function iconOf(name: string) {
  if (!name) return null
  const comp = resolveComponent(name)
  return comp ? (comp as never) : null
}

async function loadCatalog() {
  try {
    catalog.value = (await workApplyCatalog()) ?? []
  } catch {
    catalog.value = []
  }
}

/* ---------- 列表 ---------- */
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
    counts.value = { ...((await workApplyCounts()) ?? {}) }
  } catch {
    /* counts optional */
  }
}

const searchModel = ref<Record<string, string>>({ q: '', formKey: '' })

const searchFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'oa.workApply.searchQ',
    placeholderKey: 'oa.workApply.placeholderQ',
    width: 240,
  },
  {
    key: 'formKey',
    labelKey: 'oa.workApply.formType',
    type: 'select',
    width: 180,
    options: catalog.value.map((c) => ({ label: typeName(c), value: c.key })),
  },
])

const list = useListPage<WorkApply>({
  fetch: async (params) => {
    const data = await listWorkApplies({
      page: Number(params.page),
      size: Number(params.size),
      sort: (params.sort as string) || undefined,
      q: searchModel.value.q || undefined,
      status: activeStatus.value === 'all' ? '' : activeStatus.value,
      ...(searchModel.value.formKey ? { filters: { form_key: searchModel.value.formKey } } : {}),
    })
    return { items: data.items, total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

const columns: ListColumn[] = [
  { prop: 'displayNo', labelKey: 'oa.workApply.columns.displayNo', width: 150, fixed: 'left', sortable: 'display_no' },
  { prop: 'formName', labelKey: 'oa.workApply.columns.formName', minWidth: 130 },
  { prop: 'applicantName', labelKey: 'oa.workApply.columns.applicantName', width: 110 },
  { prop: 'location', labelKey: 'oa.workApply.columns.location', minWidth: 160 },
  { prop: 'workTime', labelKey: 'oa.workApply.columns.time', minWidth: 180 },
  { prop: 'status', labelKey: 'oa.workApply.columns.status', width: 100 },
  { prop: 'createTime', labelKey: 'oa.workApply.columns.createTime', width: 165, sortable: 'create_time' },
]

function switchStatus(v: string) {
  activeStatus.value = v
  list.query.page = 1
  list.refresh()
}

function summaryOf(row: WorkApply): WorkApply['data'] {
  const d = row.data
  return (d && typeof d === 'object' ? d : {}) as WorkApply['data']
}

function rowActions(row: WorkApply): ActionItem[] {
  const actions: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  if (row.status === 'running' && row.applicantId === auth.user?.id) {
    actions.push({
      key: 'cancel',
      tip: 'oa.workApply.cancel',
      danger: true,
      confirm: 'oa.workApply.cancelConfirm',
    })
  }
  return actions
}

function onRowAction(key: string, row: WorkApply) {
  if (key === 'detail') {
    void openDetail(row)
    return
  }
  if (key === 'cancel') {
    void doCancel(row)
  }
}

/* ---------- 页内发起作业申请（选类型视图 / 表单视图，替代原全屏弹窗） ---------- */
const view = ref<'list' | 'picker' | 'form'>('list')
const currentType = ref<WorkApplyCatalogItem | null>(null)
const formData = ref<Record<string, unknown>>({})
const rendererRef = ref<InstanceType<typeof FormRenderer> | null>(null)
const submitting = ref(false)
const railCollapsed = ref(false)

function draftKeyOf(type: WorkApplyCatalogItem) {
  return `oa.draft.${auth.user?.id ?? 'anon'}.${type.key}`
}

function persistLocalDraft(type: WorkApplyCatalogItem) {
  try {
    localStorage.setItem(draftKeyOf(type), JSON.stringify({ data: formData.value }))
  } catch {
    /* storage 不可用时静默跳过 */
  }
}

function openCreate() {
  currentType.value = null
  formData.value = {}
  view.value = 'picker'
  if (!catalog.value.length) void loadCatalog()
}

function pickType(item: WorkApplyCatalogItem) {
  currentType.value = item
  let restored = false
  try {
    const raw = localStorage.getItem(draftKeyOf(item))
    if (raw) {
      const draft = JSON.parse(raw) as { data?: Record<string, unknown> }
      if (draft.data && Object.keys(draft.data).length) {
        formData.value = { ...draft.data }
        restored = true
      }
    }
  } catch {
    /* 草稿损坏时按新单处理 */
  }
  if (!restored) formData.value = { applicant: auth.user?.id }
  previewNodes.value = []
  view.value = 'form'
  void nextTick(() => {
    void loadFlowPreview()
    void loadRecent()
  })
}

function backToTypes() {
  if (currentType.value) persistLocalDraft(currentType.value)
  currentType.value = null
  formData.value = {}
  view.value = 'picker'
}

function closeCreate() {
  if (currentType.value) persistLocalDraft(currentType.value)
  view.value = 'list'
  currentType.value = null
  formData.value = {}
  void list.refresh()
}

/** 保存草稿：落到本地（OA 单据无服务端草稿态），下次进入同类型自动恢复 */
function saveDraft() {
  if (!currentType.value) return
  try {
    localStorage.setItem(draftKeyOf(currentType.value), JSON.stringify({ data: formData.value }))
    ElMessage.success(t('oa.workApply.draftSaved'))
  } catch {
    /* storage 不可用时静默跳过 */
  }
}

async function submitApply() {
  if (!currentType.value) return
  const ok = await rendererRef.value?.validate()
  if (!ok) {
    ElMessage.warning(t('oa.workApply.fillRequired'))
    return
  }
  submitting.value = true
  try {
    await createWorkApply(currentType.value.key, formData.value)
    try {
      localStorage.removeItem(draftKeyOf(currentType.value))
    } catch {
      /* ignore */
    }
    ElMessage.success(t('oa.workApply.submitSuccess'))
    view.value = 'list'
    currentType.value = null
    formData.value = {}
    list.refresh()
    void loadCounts()
  } catch {
    /* http notifies */
  } finally {
    submitting.value = false
  }
}

/* ---------- 右栏：审批链 ---------- */
const chainOpen = ref(true)
const previewLoading = ref(false)
const previewNodes = ref<FlowPreviewNode[]>([])
let previewTimer: ReturnType<typeof setTimeout> | null = null
let previewSeq = 0

const hasFlow = computed(() => Boolean(currentType.value?.flowDefinitionCode) && flowEnabled('oa'))

const previewVars = computed<Record<string, unknown>>(() => {
  const vars: Record<string, unknown> = {}
  for (const f of currentType.value?.fields ?? []) {
    if (f.exposeVariable && f.key && formData.value[f.key] !== undefined) {
      vars[f.key] = formData.value[f.key]
    }
  }
  return vars
})

const previewVarsKey = computed(() => JSON.stringify(previewVars.value))

watch(previewVarsKey, () => {
  if (!currentType.value || !hasFlow.value) return
  if (previewTimer) clearTimeout(previewTimer)
  previewTimer = setTimeout(() => void loadFlowPreview(), 500)
})

async function loadFlowPreview() {
  const code = currentType.value?.flowDefinitionCode
  if (!code || !hasFlow.value) {
    previewNodes.value = []
    return
  }
  const seq = ++previewSeq
  previewLoading.value = true
  try {
    const data = await previewFlow(code, previewVars.value)
    if (seq === previewSeq) previewNodes.value = data.route ?? []
  } catch {
    if (seq === previewSeq) previewNodes.value = []
  } finally {
    if (seq === previewSeq) previewLoading.value = false
  }
}

function nodeTypeTag(n: FlowPreviewNode): string {
  if (n.nodeType === 'cc') return t('oa.form.nodeCc')
  if (n.nodeType === 'condition') return t('oa.form.nodeCondition')
  if (n.nodeType === 'executor') return t('oa.form.nodeExecutor')
  if (n.signMode === 'and') return t('oa.form.signAnd')
  if (n.signMode === 'sequential') return t('oa.form.signSeq')
  return t('oa.form.signOr')
}

/* ---------- 右栏：最近提交的同类作业申请 ---------- */
const recentOpen = ref(true)
const recentLoading = ref(false)
const recentItems = ref<WorkApply[]>([])

async function loadRecent() {
  const type = currentType.value
  if (!type) return
  recentLoading.value = true
  try {
    const res = await listWorkApplies({
      page: 1,
      size: 5,
      filters: { form_key: type.key },
    })
    recentItems.value = res.items ?? []
  } catch {
    recentItems.value = []
  } finally {
    recentLoading.value = false
  }
}

onBeforeUnmount(() => {
  if (previewTimer) clearTimeout(previewTimer)
})

/* ---------- 详情抽屉 ---------- */
const drawerVisible = ref(false)
const detail = ref<WorkApplyDetail | null>(null)
const detailLoading = ref(false)

async function openDetail(row: WorkApply) {
  detail.value = null
  drawerVisible.value = true
  detailLoading.value = true
  try {
    detail.value = await getWorkApply(row.id)
  } catch {
    /* http notifies */
  } finally {
    detailLoading.value = false
  }
}

const timeline = computed<TimelineRecord[]>(() =>
  (detail.value?.timeline ?? []).map((r) => ({ ...r, action: r.action as ApprovalAction })),
)

const canCancel = computed(
  () => detail.value?.status === 'running' && detail.value.applicantId === auth.user?.id,
)

async function doCancel(row: WorkApply) {
  try {
    await ElMessageBox.confirm(t('oa.workApply.cancelConfirm'), {
      type: 'warning',
      confirmButtonText: t('common.action.confirm'),
      cancelButtonText: t('common.action.cancel'),
    })
  } catch {
    return
  }
  try {
    await cancelWorkApply(row.id)
    ElMessage.success(t('oa.workApply.cancelDone'))
    if (detail.value?.id === row.id) drawerVisible.value = false
    list.refresh()
    void loadRecent()
  } catch {
    /* http notifies */
  }
}

onMounted(() => {
  void loadCatalog()
  void loadCounts()
})
</script>

<template>
  <ListPage v-if="view === 'list'" :title="t('oa.workApply.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'oa:workapply:create'" type="primary" @click="openCreate">
        {{ t('oa.workApply.create') }}
      </el-button>
      <el-button @click="list.refresh()">{{ t('common.action.refresh') }}</el-button>
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="list.search()"
        @reset="searchModel = { q: '', formKey: '' }; list.reset()"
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
          <el-button link type="primary" @click="openDetail(row)">
            {{ row.displayNo }}
          </el-button>
        </template>
        <template #formName="{ row }">{{ row.formName }}</template>
        <template #applicantName="{ row }">{{ row.applicantName || '-' }}</template>
        <template #location="{ row }">{{ summaryOf(row).work_location || '-' }}</template>
        <template #workTime="{ row }">{{ summaryOf(row).work_time || '-' }}</template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="oa.status" />
        </template>
        <template #createTime="{ row }">{{ row.createTime }}</template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="110"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar
                :actions="rowActions(row)"
                @select="(key: string) => onRowAction(key, row)"
              />
            </template>
          </el-table-column>
        </template>
        <template #cardFooter="{ row }">
          <div class="card-actions">
            <ActionBar
              :actions="rowActions(row)"
              @select="(key: string) => onRowAction(key, row)"
            />
          </div>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 页内新建作业申请：遵循 .bs-page 体系，不再用全屏弹窗 -->
  <div v-else class="bs-page bs-page--scroll wa-create-page">
    <!-- 第 1 步：选择作业类型 -->
    <div v-if="view === 'picker'" class="bs-page-card picker-card">
      <PageHeader :title="t('oa.workApply.createTitle')">
        <template #actions>
          <BackButton @click="closeCreate" />
        </template>
      </PageHeader>
      <div class="picker-tip">{{ t('oa.workApply.catalogTip') }}</div>
      <div v-if="catalog.length" class="type-grid">
        <div
          v-for="item in catalog"
          :key="item.key"
          class="type-card"
          role="button"
          tabindex="0"
          @click="pickType(item)"
          @keyup.enter="pickType(item)"
        >
          <div class="type-icon">
            <el-icon :size="22"><component :is="iconOf(item.icon) || 'Document'" /></el-icon>
          </div>
          <div class="type-body">
            <div class="type-name">{{ typeName(item) }}</div>
            <div class="type-desc">{{ item.description || '-' }}</div>
          </div>
        </div>
      </div>
      <el-empty v-else :description="t('oa.workApply.noCatalog')" />
    </div>

    <!-- 第 2 步：左表单 + 右辅助栏 -->
    <template v-else-if="currentType">
      <div class="bs-page-card apply-header-card">
        <PageHeader :title="typeName(currentType)">
          <template #actions>
            <el-button
              circle
              :icon="railCollapsed ? Expand : Fold"
              :title="railCollapsed ? t('oa.form.expandRail') : t('oa.form.collapseRail')"
              :aria-label="railCollapsed ? t('oa.form.expandRail') : t('oa.form.collapseRail')"
              @click="railCollapsed = !railCollapsed"
            />
            <BackButton @click="closeCreate" />
          </template>
        </PageHeader>
        <div class="apply-meta">
          <el-tag size="small" effect="plain">{{ t('oa.workApply.formType') }}</el-tag>
          <span class="apply-desc">{{ currentType.name }}</span>
        </div>
      </div>

      <div class="apply-columns">
        <div class="apply-main-col">
          <div class="bs-page-card apply-form-card">
            <div class="type-switch-row">
              <el-button link type="primary" @click="backToTypes">{{ t('oa.workApply.prevStep') }}</el-button>
            </div>
            <el-alert
              v-if="!currentType.flowDefinitionCode || !flowEnabled('oa')"
              type="info"
              :title="t('oa.form.directPassTip')"
              :closable="false"
              class="direct-tip"
            />
            <FormRenderer
              ref="rendererRef"
              v-model="formData"
              :fields="currentType.fields ?? []"
              :sections="currentType.sections ?? []"
            />
            <div class="apply-actionbar">
              <div class="actionbar-left">
                <el-button @click="saveDraft">{{ t('common.action.saveDraft') }}</el-button>
              </div>
              <div class="actionbar-right">
                <el-button v-if="flowEnabled('oa')" type="primary" :loading="submitting" @click="submitApply">
                  {{ t('common.action.submitApproval') }}
                </el-button>
              </div>
            </div>
          </div>
        </div>

        <aside v-show="!railCollapsed" class="apply-rail">
          <section class="bs-page-card rail-card">
            <div
              class="rail-card-header"
              role="button"
              tabindex="0"
              @click="chainOpen = !chainOpen"
              @keydown.enter="chainOpen = !chainOpen"
            >
              <span class="rail-title">{{ t('oa.form.chainTitle') }}</span>
              <div class="rail-tools" @click.stop>
                <el-button
                  v-if="hasFlow"
                  link
                  size="small"
                  :icon="Refresh"
                  :loading="previewLoading"
                  :title="t('oa.form.chainRefresh')"
                  :aria-label="t('oa.form.chainRefresh')"
                  @click="loadFlowPreview"
                />
                <el-button link size="small" :icon="chainOpen ? ArrowUp : ArrowDown" @click="chainOpen = !chainOpen" />
              </div>
            </div>
            <div v-show="chainOpen" v-loading="previewLoading" class="rail-body">
              <template v-if="hasFlow">
                <el-empty
                  v-if="!previewLoading && !previewNodes.length"
                  :description="t('oa.form.flowPreviewEmpty')"
                  :image-size="56"
                />
                <template v-else>
                  <el-timeline class="chain-timeline">
                    <el-timeline-item
                      v-for="(n, idx) in previewNodes"
                      :key="`${n.seq}-${n.nodeName}`"
                      :type="idx === 0 ? 'primary' : ''"
                      :hollow="idx !== 0"
                    >
                      <div class="chain-node-line">
                        <span class="chain-node-name">{{ n.nodeName }}</span>
                        <el-tag size="small" effect="plain" :type="n.nodeType === 'approval' ? 'primary' : 'info'">
                          {{ nodeTypeTag(n) }}
                        </el-tag>
                      </div>
                      <div v-if="n.approverNames?.length" class="chain-approvers">
                        {{ n.approverNames.join(t('common.format.listSep')) }}
                      </div>
                      <div
                        v-else-if="n.nodeType === 'approval' || n.nodeType === 'executor'"
                        class="chain-approvers is-muted"
                      >
                        {{ n.approverNote || t('oa.form.chainPendingNames') }}
                      </div>
                    </el-timeline-item>
                  </el-timeline>
                  <div class="chain-note">{{ t('oa.form.flowPreviewNote') }}</div>
                </template>
              </template>
              <div v-else class="chain-direct">{{ t('oa.form.directPassTip') }}</div>
            </div>
          </section>

          <section class="bs-page-card rail-card">
            <div
              class="rail-card-header"
              role="button"
              tabindex="0"
              @click="recentOpen = !recentOpen"
              @keydown.enter="recentOpen = !recentOpen"
            >
              <div class="rail-title-wrap">
                <span class="rail-title">{{ t('oa.form.recentTitle') }}</span>
                <el-tag v-if="recentItems.length" size="small" type="info" round>{{ recentItems.length }}</el-tag>
              </div>
              <div class="rail-tools" @click.stop>
                <el-button
                  link
                  size="small"
                  :icon="Refresh"
                  :loading="recentLoading"
                  :aria-label="t('common.action.refresh')"
                  @click="loadRecent"
                />
                <el-button link size="small" :icon="recentOpen ? ArrowUp : ArrowDown" @click="recentOpen = !recentOpen" />
              </div>
            </div>
            <div v-show="recentOpen" v-loading="recentLoading" class="rail-body">
              <el-empty
                v-if="!recentLoading && !recentItems.length"
                :description="t('oa.form.recentEmpty')"
                :image-size="56"
              />
              <div v-else class="recent-list">
                <button
                  v-for="item in recentItems"
                  :key="item.id"
                  type="button"
                  class="recent-item"
                  @click="openDetail(item)"
                >
                  <div class="recent-top">
                    <span class="recent-no">{{ item.displayNo }}</span>
                    <StatusTag :status="item.status" i18n-prefix="oa.status" />
                  </div>
                  <div class="recent-time">{{ item.createTime }}</div>
                </button>
              </div>
            </div>
          </section>
        </aside>
      </div>
    </template>
  </div>

  <!-- 详情 -->
  <el-drawer
    v-model="drawerVisible"
    :title="detail ? `${detail.displayNo} ${detail.formName}` : t('oa.workApply.detail')"
    size="var(--bs-layout-drawer-md)"
  >
    <div v-if="detail" v-loading="detailLoading" class="drawer-body">
      <el-descriptions :column="2" border>
        <el-descriptions-item :label="t('oa.workApply.columns.displayNo')">
          {{ detail.displayNo }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('oa.workApply.columns.formName')">
          {{ detail.formName }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('oa.workApply.columns.applicantName')">
          {{ detail.applicantName || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('oa.workApply.columns.status')">
          <StatusTag :status="detail.status" i18n-prefix="oa.status" />
        </el-descriptions-item>
        <el-descriptions-item :label="t('oa.workApply.columns.createTime')">
          {{ detail.createTime }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('oa.workApply.columns.time')">
          {{ detail.data?.work_time || '-' }}
        </el-descriptions-item>
      </el-descriptions>

      <div class="section-title">{{ t('oa.workApply.formData') }}</div>
      <FormRenderer :fields="detail.schema?.fields ?? []" :sections="detail.schema?.sections ?? []" :model-value="detail.formData" disabled />

      <div class="section-title">{{ t('approval.approval.timeline') }}</div>
      <ApprovalTimeline :records="timeline" :loading="detailLoading" />

      <div v-if="canCancel" class="drawer-actions">
        <el-button type="danger" @click="doCancel(detail)">{{ t('oa.workApply.cancel') }}</el-button>
      </div>
    </div>
  </el-drawer>
</template>

<style scoped>
.wa-create-page {
  flex-direction: column;
}

.picker-card {
  flex-shrink: 0;
}

.picker-tip {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
  margin-bottom: var(--bs-space-3);
}

.type-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
  gap: var(--bs-space-3);
}

.type-card {
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  cursor: pointer;
  transition:
    border-color var(--bs-motion-fast) var(--bs-motion-curve),
    box-shadow var(--bs-motion-fast) var(--bs-motion-curve);
}

.type-card:hover {
  border-color: var(--bs-color-primary);
  box-shadow: var(--bs-shadow-elevation2);
}

.type-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-light);
  color: var(--bs-color-primary);
  flex-shrink: 0;
}

.type-body {
  flex: 1;
  min-width: 0;
}

.type-name {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.type-desc {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.apply-header-card {
  flex-shrink: 0;
}

.apply-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.apply-desc {
  color: var(--bs-color-fg-secondary);
}

.apply-columns {
  display: flex;
  flex-direction: row;
  align-items: flex-start;
  gap: var(--bs-space-3);
  width: 100%;
  flex-shrink: 0;
}

.apply-main-col {
  flex: 1 1 0;
  min-width: 0;
}

.apply-form-card {
  display: flex;
  flex-direction: column;
}

.type-switch-row {
  display: flex;
  justify-content: flex-end;
  margin-bottom: var(--bs-space-2);
}

.apply-actionbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  margin-top: var(--bs-space-4);
  padding-top: var(--bs-space-3);
  border-top: 1px solid var(--bs-color-border-subtle);
}

.actionbar-left,
.actionbar-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

.apply-rail {
  flex: 0 0 340px;
  width: 340px;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
  min-width: 0;
}

.rail-card {
  flex-shrink: 0;
}

.rail-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
  cursor: pointer;
  user-select: none;
}

.rail-title-wrap {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.rail-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
}

.rail-tools {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
}

.rail-body {
  margin-top: var(--bs-space-3);
}

.chain-timeline {
  padding-left: var(--bs-space-1);
}

.chain-node-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

.chain-node-name {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-default);
  font-weight: 500;
}

.chain-approvers {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
  line-height: 1.5;
  word-break: break-word;
}

.chain-approvers.is-muted {
  color: var(--bs-color-fg-muted);
}

.chain-note {
  margin-top: var(--bs-space-2);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.5;
}

.chain-direct {
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.6;
}

.recent-list {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.recent-item {
  display: block;
  width: 100%;
  text-align: left;
  padding: var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-sm);
  background: var(--bs-color-bg-surface);
  cursor: pointer;
  transition: border-color var(--bs-motion-fast) var(--bs-motion-curve);
}

.recent-item:hover {
  border-color: var(--bs-color-primary);
}

.recent-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.recent-no {
  color: var(--bs-color-primary);
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 500;
}

.recent-time {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.direct-tip {
  margin-bottom: var(--bs-space-3);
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

.drawer-actions {
  display: flex;
  justify-content: flex-end;
}

.card-actions {
  display: flex;
  justify-content: flex-end;
  padding: var(--bs-space-2) 0;
}

@media (max-width: 1100px) {
  .apply-columns {
    flex-direction: column;
  }

  .apply-main-col,
  .apply-rail {
    width: 100%;
    flex: 0 0 auto;
  }
}

@media (max-width: 767px) {
  .actionbar-left,
  .actionbar-right {
    width: 100%;
  }
}
</style>
