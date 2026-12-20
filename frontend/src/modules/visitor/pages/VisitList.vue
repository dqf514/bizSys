<script setup lang="ts">
/** 访客登记与审批（B3）：多渠道预约登记 → 逐级审批 → 下发通行凭证 → 签入签出。 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import { useDictOptions } from '@/composables/useDict'
import { useFlowCapability } from '@/composables/useFlowCapability'
import {
  approveVisitorVisit,
  cancelVisitorVisit,
  checkInVisitorVisit,
  checkOutVisitorVisit,
  createVisitorInvite,
  createVisitorVisit,
  exportVisitorVisits,
  getVisitorVisit,
  listVisitorVisits,
  listVisitorZones,
  submitVisitorVisit,
  visitorVisitCounts,
} from '@/api/visitor'
import type { VisitorInviteLink, VisitorVisit, VisitorZone } from '@/api/types'

defineOptions({ name: 'VisitList' })

const { t } = useI18n()
const { load: loadFlowCaps, flowEnabled } = useFlowCapability()
const typeOpts = useDictOptions('visitor_type')
const sourceOpts = useDictOptions('visitor_source')

const searchModel = ref<Record<string, any>>({ q: '', visitor_type: '', source: '' })
const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'visitor.visit.searchName', placeholderKey: 'visitor.visit.placeholderName', width: 260 },
  {
    key: 'visitor_type',
    labelKey: 'visitor.visit.visitorType',
    type: 'select',
    options: typeOpts.opts.value,
    width: 170,
  },
  {
    key: 'source',
    labelKey: 'visitor.visit.source',
    type: 'select',
    options: sourceOpts.opts.value,
    width: 170,
  },
])

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'pending', labelKey: 'visitor.visit.statusPending', count: 0 },
  { value: 'approving', labelKey: 'visitor.visit.statusApproving', count: 0 },
  { value: 'approved', labelKey: 'visitor.visit.statusApproved', count: 0 },
  { value: 'visiting', labelKey: 'visitor.visit.statusVisiting', count: 0 },
  { value: 'left', labelKey: 'visitor.visit.statusLeft', count: 0 },
  { value: 'overdue', labelKey: 'visitor.visit.statusOverdue', count: 0 },
  { value: 'rejected', labelKey: 'visitor.visit.statusRejected', count: 0 },
])

const counts = ref<Record<string, number>>({})

async function loadCounts() {
  try {
    counts.value = (await visitorVisitCounts()) ?? {}
    for (const tab of statusTabs.value) {
      if (tab.value === 'all') continue
      tab.count = counts.value[tab.value] ?? 0
    }
    const allTab = statusTabs.value.find((x) => x.value === 'all')
    if (allTab) allTab.count = counts.value.all ?? 0
  } catch {
    /* counts optional */
  }
}

onMounted(() => {
  void loadCounts()
  void loadFlowCaps()
})

function buildFilters(params: Record<string, unknown>) {
  return {
    ...((params.filters as Record<string, unknown>) || {}),
    visitor_type: searchModel.value.visitor_type || undefined,
    source: searchModel.value.source || undefined,
  }
}

const list = useListPage<VisitorVisit>({
  fetch: async (params) => {
    const data = await listVisitorVisits({
      ...params,
      q: searchModel.value.q || undefined,
      filters: buildFilters(params),
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  exportFn: (params) =>
    exportVisitorVisits({
      ...params,
      q: searchModel.value.q || undefined,
      filters: buildFilters(params),
    }),
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

const columns: ListColumn[] = [
  { prop: 'visitNo', labelKey: 'visitor.visit.no', width: 170, fixed: 'left' },
  { prop: 'visitorName', labelKey: 'visitor.visit.visitorName', width: 110 },
  { prop: 'visitorCompany', labelKey: 'visitor.visit.visitorCompany', minWidth: 150 },
  { prop: 'visitorTypeText', labelKey: 'visitor.visit.visitorType', width: 110 },
  { prop: 'hostName', labelKey: 'visitor.visit.hostName', width: 100 },
  { prop: 'zoneNames', labelKey: 'visitor.visit.zoneNames', minWidth: 140 },
  { prop: 'planStart', labelKey: 'visitor.visit.planStart', width: 160 },
  { prop: 'credentialNo', labelKey: 'visitor.visit.credentialNo', width: 165 },
  { prop: 'status', labelKey: 'visitor.visit.status', width: 105, sortable: 'status' },
  { prop: 'createTime', labelKey: 'visitor.visit.createTime', width: 160, sortable: 'create_time' },
]

function rowActions(row: VisitorVisit): ActionItem[] {
  const s = String(row.status)
  const acts: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  if (s === 'pending') {
    if (flowEnabled('visitor_visit')) {
      // 流程总开关启用时，后端**禁止**域内遗留审批链（approve/reject 一律 70005），
      // 内网单据必须先走 POST /visits/{id}/submit 进通用引擎。
      acts.push({ key: 'submit', tip: 'common.action.submitApproval', perm: 'visitor:visit:submit' })
    } else {
      acts.push({ key: 'approve', tip: 'visitor.visit.approve', perm: 'visitor:visit:review' })
      acts.push({ key: 'reject', tip: 'visitor.visit.reject', perm: 'visitor:visit:review' })
    }
    acts.push({ key: 'cancel', tip: 'visitor.visit.cancel', danger: true, perm: 'visitor:visit:review' })
  }
  if (s === 'approved') {
    acts.push({ key: 'checkin', tip: 'visitor.visit.checkin', perm: 'visitor:visit:checkin' })
  }
  if (s === 'visiting' || s === 'overdue') {
    acts.push({ key: 'checkout', tip: 'visitor.visit.checkout', perm: 'visitor:visit:checkin' })
  }
  return acts
}

/** 行内「提交审批」：单据已是 pending（建单时只落库 / 流程开关曾关闭） */
async function submitRow(row: VisitorVisit) {
  try {
    await submitVisitorVisit(row.id)
    ElMessage.success(t('common.message.submitSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}

/* ---------------- 详情 ---------------- */
const detailVisible = ref(false)
const detail = ref<VisitorVisit | null>(null)
/** 当前 Tab（0.79.0 列表查看统一：相关内容 Tab 陈列，对齐往来单位抽屉范式） */
const detailTab = ref('basic')

async function openDetail(row: VisitorVisit) {
  try {
    detail.value = await getVisitorVisit(row.id)
    detailTab.value = 'basic'
    detailVisible.value = true
  } catch {
    /* http notifies */
  }
}

/** 通行事件类型 → 文案（与合规审计页同一套键：visitor.audit.event<Camel>，缺键回落原码） */
function eventText(type: string) {
  const key = `visitor.audit.event${type
    .split('_')
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join('')}`
  const label = t(key)
  return label === key ? type : label
}

/* ---------------- 审批 ---------------- */
const reviewVisible = ref(false)
const reviewTarget = ref<VisitorVisit | null>(null)
const reviewForm = ref<{ action: 'approve' | 'reject'; level: string; comment: string }>({
  action: 'approve',
  level: '',
  comment: '',
})

function openReview(row: VisitorVisit, action: 'approve' | 'reject') {
  reviewTarget.value = row
  const pending = String(row.requiredLevels || '')
    .split(',')
    .filter((lv) => lv && !String(row.approvedLevels || '').split(',').includes(lv))[0]
  reviewForm.value = { action, level: pending || '', comment: '' }
  reviewVisible.value = true
}

async function submitReview() {
  const target = reviewTarget.value
  if (!target) return
  try {
    await approveVisitorVisit(target.id, {
      level: reviewForm.value.level || undefined,
      action: reviewForm.value.action,
      comment: reviewForm.value.comment,
    })
    ElMessage.success(t('common.message.submitSuccess'))
    reviewVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  }
}

/* ---------------- 登记来访 ---------------- */
const zones = ref<VisitorZone[]>([])
const createVisible = ref(false)
/** 建单防重入（按钮 loading + 函数内守卫双保险） */
const creating = ref(false)
const createForm = ref<Record<string, any>>({
  visitor_name: '',
  visitor_company: '',
  visitor_type: 'customer',
  id_no: '',
  phone: '',
  plate_no: '',
  host_name: '',
  host_dept_name: '',
  purpose: '',
  source: 'web',
  zone_ids: [] as number[],
  escort_names: '',
  plan_start: '',
  plan_end: '',
  remark: '',
})

async function loadZones() {
  try {
    const data = await listVisitorZones({ page: 1, size: 200, status: 'enabled' })
    zones.value = data.items ?? []
  } catch {
    /* optional */
  }
}

function openCreate() {
  createForm.value = {
    visitor_name: '',
    visitor_company: '',
    visitor_type: 'customer',
    id_no: '',
    phone: '',
    plate_no: '',
    host_name: '',
    host_dept_name: '',
    purpose: '',
    source: 'web',
    zone_ids: [],
    escort_names: '',
    plan_start: '',
    plan_end: '',
    remark: '',
  }
  createVisible.value = true
  void loadZones()
}

async function submitCreate(submit = true) {
  // 防重入：按钮没有 loading 时双击会建出两张重复的访客单
  if (creating.value) return
  const f = createForm.value
  if (!f.visitor_name) {
    ElMessage.warning(t('common.form.required'))
    return
  }
  creating.value = true
  try {
    const created = await createVisitorVisit({
      visitor_name: f.visitor_name,
      visitor_company: f.visitor_company,
      visitor_type: f.visitor_type,
      id_no: f.id_no,
      phone: f.phone,
      plate_no: f.plate_no,
      host_name: f.host_name,
      host_dept_name: f.host_dept_name,
      purpose: f.purpose,
      source: f.source,
      zone_ids: (f.zone_ids as number[]).join(','),
      escort_names: f.escort_names,
      plan_start: f.plan_start ? `${f.plan_start} 00:00:00` : null,
      plan_end: f.plan_end ? `${f.plan_end} 23:59:59` : null,
      remark: f.remark,
    })
    if (submit && flowEnabled('visitor_visit')) {
      // 建单只落库（status=pending）；提交审批是**独立端点**（无请求体，流程变量由后端从单据行推导）
      try {
        await submitVisitorVisit(created.id)
        ElMessage.success(t('common.message.submitSuccess'))
      } catch {
        // 单据已建但提交失败 —— 说清楚，否则用户以为整条都没存，会重复建单
        ElMessage.warning(t('visitor.visit.createdButSubmitFailed'))
        createVisible.value = false
        list.refresh()
        return
      }
    } else {
      ElMessage.success(t('common.message.createSuccess'))
    }
    createVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    creating.value = false
  }
}

/* ---------------- 签入 / 签出 / 取消 ---------------- */
const checkVisible = ref(false)
const checkTarget = ref<VisitorVisit | null>(null)
const checkForm = ref<{ method: string; device_id: string }>({ method: 'qrcode', device_id: '' })

function openCheckin(row: VisitorVisit) {
  checkTarget.value = row
  checkForm.value = { method: 'qrcode', device_id: '' }
  checkVisible.value = true
}

async function submitCheckin() {
  const target = checkTarget.value
  if (!target) return
  try {
    await checkInVisitorVisit(target.id, {
      method: checkForm.value.method,
      device_id: checkForm.value.device_id,
    })
    ElMessage.success(t('common.message.submitSuccess'))
    checkVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  }
}

async function doCheckout(row: VisitorVisit) {
  try {
    await checkOutVisitorVisit(row.id, { method: 'qrcode' })
    ElMessage.success(t('common.message.submitSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}

async function doCancel(row: VisitorVisit) {
  try {
    await cancelVisitorVisit(row.id)
    ElMessage.success(t('common.message.submitSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}

function onRowAction(key: string, row: VisitorVisit) {
  if (key === 'detail') void openDetail(row)
  else if (key === 'submit') void submitRow(row)
  else if (key === 'approve') openReview(row, 'approve')
  else if (key === 'reject') openReview(row, 'reject')
  else if (key === 'cancel') void doCancel(row)
  else if (key === 'checkin') openCheckin(row)
  else if (key === 'checkout') void doCheckout(row)
}

function levelText(level: string) {
  return t(`visitor.visit.level${level.charAt(0).toUpperCase()}${level.slice(1)}`)
}

/* ---------------- 邀请链接（0.44.0） ---------------- */
/**
 * 无状态 HMAC 签名链接：只用来**预填并锁定被访人**，真正的闸门仍是被访人审批。
 * 链接 7 天自然过期、不可作废 —— 因此不在这里做「已生成列表」。
 */
const inviteVisible = ref(false)
const inviteLoading = ref(false)
const invite = ref<VisitorInviteLink | null>(null)

async function openInvite() {
  if (inviteLoading.value) return
  inviteLoading.value = true
  try {
    invite.value = await createVisitorInvite()
    inviteVisible.value = true
  } catch {
    ElMessage.warning(t('visitor.publicApply.invite.failed'))
  } finally {
    inviteLoading.value = false
  }
}

async function copyInvite() {
  const url = invite.value?.url
  if (!url) return
  try {
    await navigator.clipboard.writeText(url)
    ElMessage.success(t('visitor.publicApply.invite.copied'))
  } catch {
    // 非安全上下文 / 隐私模式下剪贴板不可用 —— 直接把链接摆出来让用户长按复制
    void ElMessageBox.alert(url, t('visitor.publicApply.invite.title'))
  }
}
</script>

<template>
  <ListPage :title="t('visitor.visit.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'visitor:visit:create'" type="primary" @click="openCreate">
        {{ t('visitor.visit.create') }}
      </el-button>
      <el-button v-permission="'visitor:visit:create'" :loading="inviteLoading" @click="openInvite">
        {{ t('visitor.publicApply.invite.button') }}
      </el-button>
      <ExportButton v-permission="'visitor:visit:export'" :export-fn="() => list.exportList()" />
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="list.search()"
        @reset="searchModel = { q: '', visitor_type: '', source: '' }; list.reset()"
      />
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(list.query.status)"
        @update:model-value="list.setStatus($event)"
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
        <template #visitNo="{ row }">
          <el-button link type="primary" @click="openDetail(row)">
            {{ row.visitNo }}
          </el-button>
        </template>
        <template #visitorTypeText="{ row }">
          {{ row.visitorTypeText || row.visitorType || '-' }}
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="visitor.visit.status" />
        </template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="130"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar
                :actions="rowActions(row)"
                @select="(k) => onRowAction(k, row)"
              />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 0.79.0 列表查看统一：详情抽屉改 Tab 陈列（对齐往来单位抽屉范式）——
       基本信息 / 审批记录 / 样品交接 / NDA / 通行凭证 / 通行记录 / 预警，Tab 带计数徽标 -->
  <el-drawer v-model="detailVisible" :size="'var(--bs-layout-drawer-lg)'" :title="t('visitor.visit.detail')">
    <div v-if="detail" class="drawer-tabs">
      <el-tabs v-model="detailTab">
        <el-tab-pane name="basic">
          <template #label>{{ t('visitor.visit.basicInfo') }}</template>
          <el-descriptions :column="2" border>
            <el-descriptions-item :label="t('visitor.visit.no')">{{ detail.visitNo }}</el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.status')">
              <StatusTag :status="detail.status" i18n-prefix="visitor.visit.status" />
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.visitorName')">
              {{ detail.visitorName }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.visitorCompany')">
              {{ detail.visitorCompany || '-' }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.visitorType')">
              {{ detail.visitorTypeText || detail.visitorType }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.idNo')">{{ detail.idNo || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.phone')">{{ detail.phone || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.plateNo')">{{ detail.plateNo || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.hostName')">{{ detail.hostName || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.hostDeptName')">
              {{ detail.hostDeptName || '-' }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.source')">
              {{ detail.sourceText || detail.source }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.zoneNames')">
              {{ detail.zoneNames || '-' }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.escortNames')">
              {{ detail.escortNames || '-' }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.planStart')">{{ detail.planStart || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.planEnd')">{{ detail.planEnd || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.checkinAt')">{{ detail.checkinAt || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.checkoutAt')">{{ detail.checkoutAt || '-' }}</el-descriptions-item>
            <el-descriptions-item :label="t('visitor.guard.frontdesk')" :span="2">
              <div class="visit-frontdesk">
                <el-tag size="small" :type="detail.idDeposit ? 'success' : 'info'" effect="plain">
                  {{ t('visitor.guard.idDeposit') }}{{ detail.idDepositedAt ? ` · ${detail.idDepositedAt}` : '' }}
                </el-tag>
                <el-tag size="small" :type="detail.phoneDeposit ? 'success' : 'info'" effect="plain">
                  {{ t('visitor.guard.phoneDeposit') }}{{ detail.phoneDepositedAt ? ` · ${detail.phoneDepositedAt}` : '' }}
                </el-tag>
                <el-tag
                  size="small"
                  effect="plain"
                  :type="detail.cardIssuedAt ? (detail.cardReturnedAt ? 'info' : 'warning') : 'info'"
                >
                  {{
                    detail.cardIssuedAt
                      ? `${t('visitor.guard.cardNo')}: ${detail.cardNo} · ${detail.cardReturnedAt ? t('visitor.guard.cardReturned') : t('visitor.guard.cardOut')}`
                      : t('visitor.guard.cardNone')
                  }}
                </el-tag>
              </div>
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.credentialNo')">
              {{ detail.credentialNo || '-' }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('visitor.visit.purpose')" :span="2">
              {{ detail.purpose || '-' }}
            </el-descriptions-item>
          </el-descriptions>
        </el-tab-pane>

        <el-tab-pane name="approvals">
          <template #label>
            {{ t('visitor.visit.approvals') }}
            <span v-if="detail.approvals?.length" class="bs-tab-count">({{ detail.approvals.length }})</span>
          </template>
          <el-timeline v-if="detail.approvals?.length">
            <el-timeline-item
              v-for="a in detail.approvals"
              :key="a.id"
              :timestamp="a.decidedAt"
              :type="a.action === 'approve' ? 'success' : 'danger'"
            >
              {{ levelText(a.level) }} · {{ a.approverName }}
              <div class="drawer-muted">{{ a.comment }}</div>
            </el-timeline-item>
          </el-timeline>
          <el-empty v-else :description="t('common.table.empty')" :image-size="60" />
        </el-tab-pane>

        <el-tab-pane name="handovers">
          <template #label>
            {{ t('visitor.visit.handovers') }}
            <span v-if="detail.handovers?.length" class="bs-tab-count">({{ detail.handovers.length }})</span>
          </template>
          <el-table v-if="detail.handovers?.length" :data="detail.handovers" size="small" border>
            <el-table-column prop="handoverNo" :label="t('visitor.handover.handoverNo')" />
            <el-table-column prop="sampleNo" :label="t('visitor.handover.sampleNo')" />
            <el-table-column prop="handoverUserName" :label="t('visitor.handover.handoverUserName')" />
            <el-table-column prop="receiveUserName" :label="t('visitor.handover.receiveUserName')" />
            <el-table-column prop="handoverAt" :label="t('visitor.handover.handoverAt')" />
          </el-table>
          <el-empty v-else :description="t('common.table.empty')" :image-size="60" />
        </el-tab-pane>

        <el-tab-pane name="ndas">
          <template #label>
            {{ t('visitor.nda.title') }}
            <span v-if="detail.ndas?.length" class="bs-tab-count">({{ detail.ndas.length }})</span>
          </template>
          <el-table v-if="detail.ndas?.length" :data="detail.ndas" size="small" border>
            <el-table-column prop="ndaNo" :label="t('visitor.nda.ndaNo')" min-width="130" />
            <el-table-column prop="title" :label="t('visitor.nda.title2')" min-width="120" />
            <el-table-column prop="visitorName" :label="t('visitor.nda.visitorName')" width="100" />
            <el-table-column prop="signedAt" :label="t('visitor.nda.signedAt')" width="150" />
            <el-table-column :label="t('common.form.status')" width="100">
              <template #default="{ row }">
                <StatusTag :status="String(row.status)" i18n-prefix="visitor.nda.status" />
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else :description="t('common.table.empty')" :image-size="60" />
        </el-tab-pane>

        <el-tab-pane name="credentials">
          <template #label>
            {{ t('visitor.credential.title') }}
            <span v-if="detail.credentials?.length" class="bs-tab-count">({{ detail.credentials.length }})</span>
          </template>
          <el-table v-if="detail.credentials?.length" :data="detail.credentials" size="small" border>
            <el-table-column prop="credentialNo" :label="t('visitor.credential.credentialNo')" min-width="120" />
            <el-table-column prop="credentialTypeText" :label="t('visitor.credential.credentialType')" width="100" />
            <el-table-column prop="validFrom" :label="t('visitor.credential.validFrom')" width="150" />
            <el-table-column prop="validTo" :label="t('visitor.credential.validTo')" width="150" />
            <el-table-column prop="usedCount" :label="t('visitor.credential.usedCount')" width="90" align="right" />
            <el-table-column :label="t('common.form.status')" width="100">
              <template #default="{ row }">
                <StatusTag :status="String(row.status)" i18n-prefix="visitor.credential.status" />
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else :description="t('common.table.empty')" :image-size="60" />
        </el-tab-pane>

        <el-tab-pane name="accessLogs">
          <template #label>
            {{ t('visitor.audit.accessRecords') }}
            <span v-if="detail.accessLogs?.length" class="bs-tab-count">({{ detail.accessLogs.length }})</span>
          </template>
          <el-table v-if="detail.accessLogs?.length" :data="detail.accessLogs" size="small" border>
            <el-table-column :label="t('visitor.audit.eventType')" width="110">
              <template #default="{ row }">{{ eventText(String(row.eventType)) }}</template>
            </el-table-column>
            <el-table-column prop="zoneName" :label="t('visitor.audit.zoneName')" min-width="110" />
            <el-table-column :label="t('visitor.audit.result')" width="90">
              <template #default="{ row }">
                <el-tag
                  size="small"
                  effect="light"
                  round
                  :type="row.result === 'pass' ? 'success' : 'danger'"
                >
                  {{ row.result === 'pass' ? t('visitor.audit.resultPass') : t('visitor.audit.resultDeny') }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="happenedAt" :label="t('visitor.audit.happenedAt')" width="160" />
          </el-table>
          <el-empty v-else :description="t('common.table.empty')" :image-size="60" />
        </el-tab-pane>

        <el-tab-pane name="alerts">
          <template #label>
            {{ t('visitor.alert.title') }}
            <span v-if="detail.alerts?.length" class="bs-tab-count">({{ detail.alerts.length }})</span>
          </template>
          <el-table v-if="detail.alerts?.length" :data="detail.alerts" size="small" border>
            <el-table-column prop="alertTypeText" :label="t('visitor.alert.alertType')" width="110" />
            <el-table-column :label="t('visitor.alert.level')" width="80">
              <template #default="{ row }">
                {{ t(`visitor.alert.level${String(row.level || '').replace(/^./, (c) => c.toUpperCase())}`) }}
              </template>
            </el-table-column>
            <el-table-column prop="message" :label="t('visitor.alert.message')" min-width="160" />
            <el-table-column prop="occurredAt" :label="t('visitor.alert.occurredAt')" width="160" />
            <el-table-column :label="t('common.form.status')" width="100">
              <template #default="{ row }">
                <StatusTag :status="String(row.status)" i18n-prefix="visitor.alert.status" />
              </template>
            </el-table-column>
          </el-table>
          <el-empty v-else :description="t('common.table.empty')" :image-size="60" />
        </el-tab-pane>
      </el-tabs>
    </div>
  </el-drawer>

  <el-dialog v-model="reviewVisible" :width="'var(--bs-layout-dialog-sm)'" :title="t('visitor.visit.approvalTitle')">
    <el-form label-position="top">
      <el-form-item :label="t('visitor.visit.level')">
        <el-input :model-value="levelText(reviewForm.level)" disabled />
      </el-form-item>
      <el-form-item :label="t('visitor.visit.comment')">
        <el-input v-model="reviewForm.comment" type="textarea" :rows="3" :maxlength="1000" show-word-limit />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="reviewVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button
        :type="reviewForm.action === 'approve' ? 'primary' : 'danger'"
        @click="submitReview"
      >
        {{ reviewForm.action === 'approve' ? t('visitor.visit.approve') : t('visitor.visit.reject') }}
      </el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="checkVisible" :width="'var(--bs-layout-dialog-sm)'" :title="t('visitor.visit.checkin')">
    <el-form label-position="top">
      <el-form-item :label="t('visitor.credential.method')">
        <el-select v-model="checkForm.method" style="width: 100%">
          <el-option label="QR Code" value="qrcode" />
          <el-option label="Face" value="face" />
          <el-option label="IC Card" value="ic" />
          <el-option label="Plate" value="plate" />
          <el-option label="Manual" value="manual" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('visitor.credential.deviceId')">
        <el-input v-model="checkForm.device_id" :maxlength="64" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="checkVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="submitCheckin">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="createVisible" :width="'var(--bs-layout-dialog-md)'" :title="t('visitor.visit.createTitle')">
    <el-form label-position="top">
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.visitorName')" required>
            <el-input v-model="createForm.visitor_name" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.visitorCompany')">
            <el-input v-model="createForm.visitor_company" :maxlength="128" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.visitorType')">
            <el-select v-model="createForm.visitor_type" style="width: 100%" clearable>
              <el-option
                v-for="o in typeOpts.opts.value"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.source')">
            <el-select v-model="createForm.source" style="width: 100%" clearable>
              <el-option
                v-for="o in sourceOpts.opts.value"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.idNo')">
            <el-input v-model="createForm.id_no" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.phone')">
            <el-input v-model="createForm.phone" :maxlength="32" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.hostName')">
            <el-input v-model="createForm.host_name" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.hostDeptName')">
            <el-input v-model="createForm.host_dept_name" :maxlength="128" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="t('visitor.visit.selectZones')">
        <el-select v-model="createForm.zone_ids" multiple style="width: 100%" collapse-tags>
          <el-option v-for="z in zones" :key="z.id" :label="z.name" :value="z.id" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('visitor.visit.escortNames')">
        <el-input v-model="createForm.escort_names" :maxlength="500" />
      </el-form-item>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.planStart')">
            <el-date-picker v-model="createForm.plan_start" type="date" value-format="YYYY-MM-DD" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('visitor.visit.planEnd')">
            <el-date-picker v-model="createForm.plan_end" type="date" value-format="YYYY-MM-DD" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="t('visitor.visit.purpose')">
        <el-input v-model="createForm.purpose" :maxlength="255" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createVisible = false">{{ t('common.action.cancel') }}</el-button>
      <!-- 流程总开关关闭时后端会抛 70006 → 只留「保存草稿」，不显示提交入口 -->
      <el-button v-if="flowEnabled('visitor_visit')" :loading="creating" @click="submitCreate(false)">
        {{ t('common.action.saveDraft') }}
      </el-button>
      <el-button
        v-if="flowEnabled('visitor_visit')"
        v-permission="'visitor:visit:submit'"
        type="primary"
        :loading="creating"
        @click="submitCreate(true)"
      >
        {{ t('common.action.submitApproval') }}
      </el-button>
      <el-button v-else type="primary" :loading="creating" @click="submitCreate(false)">
        {{ t('common.action.save') }}
      </el-button>
    </template>
  </el-dialog>

  <!-- 邀请链接：发微信给来访者，被访人预填并锁定（0.44.0） -->
  <el-dialog
    v-model="inviteVisible"
    :width="'var(--bs-layout-dialog-sm)'"
    :title="t('visitor.publicApply.invite.title')"
  >
    <template v-if="invite">
      <el-alert type="info" :closable="false" :title="t('visitor.publicApply.invite.tip')" />
      <el-input :model-value="invite.url" readonly class="invite-url" />
      <div class="invite-meta">
        {{ t('visitor.publicApply.invite.expire') }}{{ t('common.format.colon') }}{{ invite.expireAt }}
      </div>
    </template>
    <template #footer>
      <el-button @click="inviteVisible = false">{{ t('common.action.close') }}</el-button>
      <el-button type="primary" @click="copyInvite">{{ t('visitor.publicApply.invite.copy') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.drawer-muted {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.invite-url {
  margin-top: var(--bs-space-3);
}

.invite-meta {
  margin-top: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}

.visit-frontdesk {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1);
}
</style>
