<script setup lang="ts">
/**
 * 门岗看板（0.44.0）：今天 / 明天 / 全部的预约，大字 + 直接签到签离。
 *
 * - **不复用 `GET /visitor/visits`**（那是 `visitor:visit:list` 的分页列表，含证件号掩码与导出列），
 *   走 `GET /visitor/guard/board`（`visitor:guard:view`）；
 * - 签到 / 签离仍走既有 `POST /visitor/visits/{id}/checkin|checkout`（`visitor:visit:checkin`），
 *   **不新增第二个权限码**；
 * - 窄屏行内操作放在 `#cardFooter`（既有访客页只在桌面 `#extraColumns` 放操作，窄屏会全丢）；
 * - 后端一次给全量（limit 500）+ 前端关键词过滤 → 不渲染分页条。
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import type { ListColumn } from '@/components/list/types'
import {
  checkInVisitorVisit,
  checkOutVisitorVisit,
  frontdeskVisitorVisit,
  getGuardBoard,
  scanCheckinGuard,
} from '@/api/visitor'
import type { GuardBoardItem } from '@/api/types'

defineOptions({ name: 'GuardBoard' })

const { t } = useI18n()

const loading = ref(false)
const items = ref<GuardBoardItem[]>([])
const counts = ref<Record<string, number>>({})
const scope = ref<'today' | 'tomorrow' | 'all'>('today')
const status = ref('all')
const searchModel = ref<Record<string, unknown>>({ q: '' })

/* ---------------- 扫码签到（0.85.0） ----------------
 * 扫码枪是键盘模拟：扫完自动回车 → keyup.enter 触发。也支持手工粘贴二维码内容。 */
const scanPayload = ref('')
const scanning = ref(false)

async function doScanCheckin() {
  const payload = scanPayload.value.trim()
  if (!payload) return
  scanning.value = true
  try {
    const visit = await scanCheckinGuard(payload)
    ElMessage.success(t('visitor.guard.scanSuccess', { name: visit.visitorName }))
    scanPayload.value = ''
    await load()
  } catch {
    /* 拒绝放行（黑名单 / 超窗 / 凭证无效）已由 http 层提示，且后端已留痕 */
  } finally {
    scanning.value = false
  }
}

const scopeOptions = computed(() => [
  { label: t('visitor.guard.scopeToday'), value: 'today' },
  { label: t('visitor.guard.scopeTomorrow'), value: 'tomorrow' },
  { label: t('visitor.guard.scopeAll'), value: 'all' },
])

const searchFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'visitor.visit.searchName',
    placeholderKey: 'visitor.guard.searchPlaceholder',
    width: 240,
  },
])

const statusTabs = computed<StatusTabItem[]>(() => [
  { value: 'all', labelKey: 'visitor.guard.countAll', count: counts.value.all ?? 0 },
  { value: 'pending', labelKey: 'visitor.visit.statusPending', count: counts.value.pending ?? 0 },
  { value: 'approving', labelKey: 'visitor.visit.statusApproving', count: counts.value.approving ?? 0 },
  { value: 'approved', labelKey: 'visitor.visit.statusApproved', count: counts.value.approved ?? 0 },
  { value: 'visiting', labelKey: 'visitor.visit.statusVisiting', count: counts.value.visiting ?? 0 },
  { value: 'left', labelKey: 'visitor.visit.statusLeft', count: counts.value.left ?? 0 },
  { value: 'overdue', labelKey: 'visitor.visit.statusOverdue', count: counts.value.overdue ?? 0 },
])

const columns: ListColumn[] = [
  { prop: 'visitorName', labelKey: 'visitor.visit.visitorName', minWidth: 120 },
  { prop: 'visitorCompany', labelKey: 'visitor.visit.visitorCompany', minWidth: 150 },
  { prop: 'hostName', labelKey: 'visitor.visit.hostName', width: 110 },
  { prop: 'planStart', labelKey: 'visitor.visit.planStart', width: 165 },
  { prop: 'planEnd', labelKey: 'visitor.visit.planEnd', width: 165 },
  { prop: 'zoneNames', labelKey: 'visitor.visit.zoneNames', minWidth: 140 },
  { prop: 'plateNo', labelKey: 'visitor.visit.plateNo', width: 120 },
  { prop: 'companionCount', labelKey: 'visitor.visit.companionCount', width: 110 },
  // 门岗手续（0.85.0）：证件 / 手机 / 访客卡 三件寄存状态（ResponsiveTable 走通用 #cell 分支）
  { prop: 'frontdesk', labelKey: 'visitor.guard.frontdesk', width: 170 },
  { prop: 'credentialNo', labelKey: 'visitor.visit.credentialNo', width: 165 },
  { prop: 'status', labelKey: 'visitor.visit.status', width: 110 },
]

/** 本地关键词过滤（姓名 / 单号 / 车牌 / 单位 / 被访人 / 手机号） */
const filtered = computed(() => {
  const q = String(searchModel.value.q || '').trim().toLowerCase()
  return items.value.filter((row) => {
    if (status.value !== 'all' && row.status !== status.value) return false
    if (!q) return true
    return [row.visitorName, row.visitNo, row.plateNo, row.visitorCompany, row.hostName, row.phone]
      .map((v) => String(v || '').toLowerCase())
      .some((v) => v.includes(q))
  })
})

function cellText(row: GuardBoardItem, prop: string): string {
  const v = (row as unknown as Record<string, unknown>)[prop]
  return v === null || v === undefined || v === '' ? '-' : String(v)
}

async function load() {
  loading.value = true
  try {
    const board = await getGuardBoard({
      scope: scope.value,
      status: status.value === 'all' ? '' : status.value,
    })
    items.value = board.items ?? []
    counts.value = board.counts ?? {}
  } catch {
    /* http 层已提示 */
  } finally {
    loading.value = false
  }
}

function setScope(v: string | number | boolean) {
  scope.value = v as 'today' | 'tomorrow' | 'all'
  void load()
}

function setStatus(v: string) {
  status.value = v
  void load()
}

function onReset() {
  searchModel.value = { q: '' }
}

function rowActions(row: GuardBoardItem): ActionItem[] {
  const acts: ActionItem[] = [{ key: 'detail', tip: 'visitor.guard.detail', icon: 'View' }]
  if (row.status === 'approved') {
    acts.push({
      key: 'checkin',
      tip: 'visitor.guard.checkin',
      icon: 'CircleCheck',
      perm: 'visitor:visit:checkin',
    })
  }
  if (row.status === 'visiting' || row.status === 'overdue') {
    acts.push({
      key: 'checkout',
      tip: 'visitor.guard.checkout',
      icon: 'Switch',
      perm: 'visitor:visit:checkin',
    })
  }
  // 门岗手续（0.85.0）：到场后办寄存/发卡，签离后允许补还卡
  if (['approved', 'visiting', 'overdue', 'left'].includes(row.status)) {
    acts.push({
      key: 'frontdesk',
      tip: 'visitor.guard.frontdesk',
      icon: 'Postcard',
      perm: 'visitor:visit:checkin',
    })
  }
  return acts
}

async function doCheckin(row: GuardBoardItem) {
  try {
    await checkInVisitorVisit(row.id, { method: 'manual' })
    ElMessage.success(t('visitor.guard.checkinSuccess'))
    await load()
  } catch {
    /* 拒绝放行（黑名单 / 超窗 / 越权）已由 http 层提示，且后端已留痕 */
  }
}

async function doCheckout(row: GuardBoardItem) {
  try {
    await ElMessageBox.confirm(t('visitor.guard.checkoutConfirm'), t('visitor.guard.checkout'), {
      type: 'warning',
      confirmButtonText: t('common.action.confirm'),
      cancelButtonText: t('common.action.cancel'),
    })
  } catch {
    return
  }
  try {
    await checkOutVisitorVisit(row.id, { method: 'manual' })
    ElMessage.success(t('visitor.guard.checkoutSuccess'))
    await load()
  } catch {
    /* http 层已提示 */
  }
}

/* ---------------- 详情 ---------------- */

const detailVisible = ref(false)
const detail = ref<GuardBoardItem | null>(null)

function openDetail(row: GuardBoardItem) {
  detail.value = row
  detailVisible.value = true
}

function onRowAction(key: string, row: GuardBoardItem) {
  if (key === 'detail') openDetail(row)
  else if (key === 'checkin') void doCheckin(row)
  else if (key === 'checkout') void doCheckout(row)
  else if (key === 'frontdesk') openFrontdesk(row)
}

/* ---------------- 门岗手续（0.85.0） ----------------
 * 身份证留存 / 手机保密套寄存 / 访客卡发放与回收。只提交本次真正改动/办理的项。 */
const frontdeskVisible = ref(false)
const frontdeskRow = ref<GuardBoardItem | null>(null)
const frontdeskForm = ref({ idDeposit: false, phoneDeposit: false, cardNo: '', cardReturn: false })
const frontdeskSaving = ref(false)

function openFrontdesk(row: GuardBoardItem) {
  frontdeskRow.value = row
  frontdeskForm.value = {
    idDeposit: !!row.idDeposit,
    phoneDeposit: !!row.phoneDeposit,
    cardNo: row.cardIssuedAt && !row.cardReturnedAt ? row.cardNo : '',
    cardReturn: false,
  }
  frontdeskVisible.value = true
}

function openFrontdeskFromDetail() {
  if (!detail.value) return
  const row = detail.value
  detailVisible.value = false
  openFrontdesk(row)
}

async function saveFrontdesk() {
  const row = frontdeskRow.value
  if (!row) return
  const payload: Record<string, unknown> = {}
  // 与打开时状态比对，只提交真正变化的项（后端按「传了才动」语义）
  if (frontdeskForm.value.idDeposit !== !!row.idDeposit) payload.idDeposit = frontdeskForm.value.idDeposit
  if (frontdeskForm.value.phoneDeposit !== !!row.phoneDeposit) payload.phoneDeposit = frontdeskForm.value.phoneDeposit
  const cardOut = !!row.cardIssuedAt && !row.cardReturnedAt
  if (frontdeskForm.value.cardNo.trim() && !cardOut) payload.cardNo = frontdeskForm.value.cardNo.trim()
  if (frontdeskForm.value.cardReturn) payload.cardReturn = true
  if (!Object.keys(payload).length) {
    frontdeskVisible.value = false
    return
  }
  frontdeskSaving.value = true
  try {
    await frontdeskVisitorVisit(row.id, payload)
    ElMessage.success(t('visitor.guard.frontdeskSaved'))
    frontdeskVisible.value = false
    await load()
  } catch {
    /* http 层已提示 */
  } finally {
    frontdeskSaving.value = false
  }
}

onMounted(load)
</script>

<template>
  <ListPage :title="t('visitor.guard.title')" :loading="loading">
    <template #actions>
      <el-segmented :model-value="scope" :options="scopeOptions" @change="setScope" />
      <el-button @click="load">{{ t('visitor.guard.refresh') }}</el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="load" @reset="onReset" />
    </template>

    <template #toolbar>
      <div class="guard-scan-bar">
        <el-input
          v-model="scanPayload"
          :placeholder="t('visitor.guard.scanPlaceholder')"
          clearable
          @keyup.enter="doScanCheckin"
        >
          <template #prefix>
            <el-icon><Aim /></el-icon>
          </template>
        </el-input>
        <el-button
          v-permission="'visitor:visit:checkin'"
          type="primary"
          :loading="scanning"
          @click="doScanCheckin"
        >
          {{ t('visitor.guard.scanCheckin') }}
        </el-button>
        <span class="guard-scan-tip">{{ t('visitor.guard.scanTip') }}</span>
      </div>
    </template>

    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="status" @update:model-value="setStatus" />
    </template>

    <template #table>
      <ResponsiveTable
        :columns="columns"
        :data="filtered"
        :loading="loading"
        :show-pagination="false"
        row-key="id"
      >
        <template #cell="{ row, col }">
          <StatusTag v-if="col.prop === 'status'" :status="row.status" i18n-prefix="visitor.visit.status" />
          <span v-else-if="col.prop === 'companionCount'">
            {{ row.companionCount }}
            <template v-if="row.companionNames">({{ row.companionNames }})</template>
          </span>
          <!-- 门岗手续状态（0.85.0）：证件 / 手机 / 访客卡 -->
          <div v-else-if="col.prop === 'frontdesk'" class="guard-frontdesk">
            <el-tag size="small" :type="row.idDeposit ? 'success' : 'info'" effect="plain">
              {{ t('visitor.guard.idDeposit') }}
            </el-tag>
            <el-tag size="small" :type="row.phoneDeposit ? 'success' : 'info'" effect="plain">
              {{ t('visitor.guard.phoneDeposit') }}
            </el-tag>
            <el-tag
              size="small"
              effect="plain"
              :type="row.cardIssuedAt ? (row.cardReturnedAt ? 'info' : 'warning') : 'info'"
            >
              {{
                row.cardIssuedAt
                  ? row.cardReturnedAt
                    ? t('visitor.guard.cardReturned')
                    : t('visitor.guard.cardOut')
                  : t('visitor.guard.cardNone')
              }}
            </el-tag>
          </div>
          <span v-else>{{ cellText(row, col.prop) }}</span>
        </template>

        <!-- 桌面：行内操作列 -->
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="120"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k: string) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>

        <!-- 窄屏：卡片底部按钮（既有访客页在窄屏会丢操作，这里补齐） -->
        <template #cardFooter="{ row }">
          <div class="guard-card-actions">
            <el-button size="small" @click.stop="openDetail(row)">
              {{ t('visitor.guard.detail') }}
            </el-button>
            <el-button
              v-if="row.status === 'approved'"
              v-permission="'visitor:visit:checkin'"
              type="primary"
              size="small"
              @click.stop="doCheckin(row)"
            >
              {{ t('visitor.guard.checkin') }}
            </el-button>
            <el-button
              v-if="row.status === 'visiting' || row.status === 'overdue'"
              v-permission="'visitor:visit:checkin'"
              type="primary"
              size="small"
              @click.stop="doCheckout(row)"
            >
              {{ t('visitor.guard.checkout') }}
            </el-button>
            <el-button
              v-if="['approved', 'visiting', 'overdue', 'left'].includes(row.status)"
              v-permission="'visitor:visit:checkin'"
              size="small"
              @click.stop="openFrontdesk(row)"
            >
              {{ t('visitor.guard.frontdesk') }}
            </el-button>
          </div>
        </template>
      </ResponsiveTable>
    </template>
  </ListPage>

  <el-drawer v-model="detailVisible" size="var(--bs-layout-drawer-sm)" :title="t('visitor.guard.detail')">
    <el-descriptions v-if="detail" :column="1" border>
      <el-descriptions-item :label="t('visitor.visit.no')">{{ detail.visitNo }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.visitorName')">
        {{ detail.visitorName }}
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.visitorCompany')">
        {{ detail.visitorCompany || '-' }}
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.visitorType')">
        {{ detail.visitorTypeText || detail.visitorType }}
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.phone')">{{ detail.phone || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.hostName')">
        {{ detail.hostName || '-' }}
        <template v-if="detail.hostDeptName">({{ detail.hostDeptName }})</template>
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.purpose')">{{ detail.purpose || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.zoneNames')">{{ detail.zoneNames || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.planStart')">{{ detail.planStart }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.planEnd')">{{ detail.planEnd }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.plateNo')">{{ detail.plateNo || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.guard.companions')">
        {{ detail.companionCount }}
        <template v-if="detail.companionNames">({{ detail.companionNames }})</template>
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.credentialNo')">
        {{ detail.credentialNo || '-' }}
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.checkinAt')">{{ detail.checkinAt || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.visit.checkoutAt')">{{ detail.checkoutAt || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.guard.frontdesk')">
        <div class="guard-frontdesk">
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
      <el-descriptions-item :label="t('visitor.visit.status')">
        <StatusTag :status="detail.status" i18n-prefix="visitor.visit.status" />
      </el-descriptions-item>
    </el-descriptions>
    <template #footer>
      <el-button v-if="detail" v-permission="'visitor:visit:checkin'" @click="openFrontdeskFromDetail">
        {{ t('visitor.guard.frontdesk') }}
      </el-button>
    </template>
  </el-drawer>

  <!-- 门岗手续（0.85.0）：证件 / 手机寄存 + 访客卡发放回收 -->
  <el-dialog v-model="frontdeskVisible" :title="t('visitor.guard.frontdesk')" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form v-if="frontdeskRow" label-width="110px">
      <el-form-item :label="t('visitor.guard.idDeposit')">
        <el-switch v-model="frontdeskForm.idDeposit" />
        <span class="guard-frontdesk-hint">{{ t('visitor.guard.idDepositHint') }}</span>
      </el-form-item>
      <el-form-item :label="t('visitor.guard.phoneDeposit')">
        <el-switch v-model="frontdeskForm.phoneDeposit" />
        <span class="guard-frontdesk-hint">{{ t('visitor.guard.phoneDepositHint') }}</span>
      </el-form-item>
      <el-form-item :label="t('visitor.guard.cardNo')">
        <el-input
          v-model="frontdeskForm.cardNo"
          :maxlength="32"
          :disabled="!!frontdeskRow.cardIssuedAt && !frontdeskRow.cardReturnedAt"
          :placeholder="t('visitor.guard.cardNoPlaceholder')"
        />
        <div v-if="frontdeskRow.cardIssuedAt && !frontdeskRow.cardReturnedAt" class="guard-frontdesk-hint">
          {{ t('visitor.guard.cardOutHint', { no: frontdeskRow.cardNo }) }}
        </div>
      </el-form-item>
      <el-form-item v-if="frontdeskRow.cardIssuedAt && !frontdeskRow.cardReturnedAt" :label="t('visitor.guard.cardReturn')">
        <el-button type="warning" plain @click="frontdeskForm.cardReturn = true">
          {{ t('visitor.guard.cardReturn') }}
        </el-button>
        <span v-if="frontdeskForm.cardReturn" class="guard-frontdesk-hint">{{ t('visitor.guard.cardReturnPending') }}</span>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="frontdeskVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="frontdeskSaving" @click="saveFrontdesk">
        {{ t('common.action.save') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.guard-card-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  padding-top: var(--bs-space-2);
}

.guard-card-actions :deep(.el-button) {
  min-height: 44px;
}

.guard-scan-bar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  flex-wrap: wrap;
}

.guard-scan-bar :deep(.el-input) {
  max-width: 420px;
}

.guard-scan-tip {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}

.guard-frontdesk {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1);
}

.guard-frontdesk-hint {
  margin-left: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}
</style>
