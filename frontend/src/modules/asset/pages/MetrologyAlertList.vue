<script setup lang="ts">
/**
 * 计量有效期与预警（0.45.0）。
 *
 * 预警列表是**读时算**的（不落库）：合格 / 准用且 `nextDate <= 今天 + 阈值`；
 * 一键提醒走站内信 + Redis 日去重；「超期停用」执行统一策略（资源维修中 / 有效豁免单不降级）。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import {
  cancelExemption,
  createExemption,
  enforceMetrologyStop,
  exportMetrologyAlerts,
  getExemptions,
  getInstrumentOptions,
  getMetrologyAlerts,
  getMetrologySummary,
  sendMetrologyAlerts,
} from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { MetrologyAlertRow, MetrologyExemptionRow, MetrologySummary } from '@/api/types'

defineOptions({ name: 'MetrologyAlertList' })

const NS = 'asset.metrologyAlert'
const { t } = useI18n()

const columns: ListColumn[] = [
  { prop: 'instrumentNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'instrumentName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'resourceCode', minWidth: 150, showOverflowTooltip: true },
  { prop: 'nextDate', width: 115 },
  { prop: 'days', width: 100, slot: 'days' },
  { prop: 'level', width: 100, slot: 'level' },
  { prop: 'mandatory', width: 80, slot: 'mandatory' },
  { prop: 'statusText', width: 100 },
  { prop: 'deptName', minWidth: 130, showOverflowTooltip: true },
  { prop: 'custodianName', width: 100 },
  { prop: 'agencyName', minWidth: 150, showOverflowTooltip: true },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 240 },
])

const searchModel = ref<Record<string, unknown>>({ q: '' })
const threshold = ref(30)
const rows = ref<MetrologyAlertRow[]>([])
const summary = ref<MetrologySummary | null>(null)
const loading = ref(false)

const filtered = computed(() => {
  const q = String(searchModel.value.q || '').trim().toLowerCase()
  if (!q) return rows.value
  return rows.value.filter((row) =>
    [row.instrumentNo, row.instrumentName, row.resourceCode, row.deptName, row.custodianName, row.agencyName]
      .map((v) => String(v || '').toLowerCase())
      .some((v) => v.includes(q)),
  )
})

async function load() {
  loading.value = true
  try {
    const [alertData, summaryData] = await Promise.all([
      getMetrologyAlerts(threshold.value),
      getMetrologySummary(threshold.value),
    ])
    rows.value = alertData.items ?? []
    summary.value = summaryData
  } catch {
    rows.value = []
  } finally {
    loading.value = false
  }
}

function onSearch() {
  /* 本地过滤，见 filtered */
}

function onReset() {
  searchModel.value = { q: '' }
}

async function sendAll() {
  const result = await sendMetrologyAlerts({ threshold: threshold.value })
  ElMessage.success(t(`${NS}.sendDone`, { messages: result.messages ?? 0, skipped: result.skipped ?? 0 }))
}

async function sendRow(row: MetrologyAlertRow) {
  const result = await sendMetrologyAlerts({ threshold: threshold.value, ids: [row.id] })
  ElMessage.success(t(`${NS}.sendDone`, { messages: result.messages ?? 0, skipped: result.skipped ?? 0 }))
}

async function doEnforce() {
  await ElMessageBox.confirm(t(`${NS}.enforceConfirm`), t(`${NS}.action.enforce`), { type: 'warning' })
  const result = await enforceMetrologyStop()
  ElMessage.success(t(`${NS}.enforceDone`, { stopped: result.stopped ?? 0, exempted: result.exempted ?? 0 }))
  await load()
}

function rowActions(_row: MetrologyAlertRow): ActionItem[] {
  return [
    { key: 'send', tip: `${NS}.action.send`, icon: 'Promotion', perm: 'asset:metrologyAlert:send' },
    { key: 'exempt', tip: `${NS}.action.exempt`, icon: 'CircleCheck', perm: 'asset:metrologyAlert:edit' },
  ]
}

async function onRowAction(key: string, row: MetrologyAlertRow) {
  if (key === 'send') return sendRow(row)
  if (key === 'exempt') {
    exemptDialog.instrumentNo = row.instrumentNo
    exemptDialog.reason = ''
    exemptDialog.validTo = ''
    exemptDialog.visible = true
  }
}

/* ---------------- 降级豁免 ---------------- */

const exemptDrawer = reactive({ visible: false, loading: false, rows: [] as MetrologyExemptionRow[] })
const exemptDialog = reactive({ visible: false, saving: false, instrumentNo: '', reason: '', validTo: '' })

function fetchInstruments(q: string) {
  return getInstrumentOptions(q).then((data) =>
    (data.items ?? []).map((i) => ({ id: i.id, label: `${i.code} · ${i.name}`, sub: i.statusText })),
  )
}

async function openExemptions() {
  exemptDrawer.visible = true
  exemptDrawer.loading = true
  try {
    exemptDrawer.rows = (await getExemptions(true)).items ?? []
  } catch {
    exemptDrawer.rows = []
  } finally {
    exemptDrawer.loading = false
  }
}

async function submitExemption() {
  if (!exemptDialog.instrumentNo || !exemptDialog.reason) {
    ElMessage.warning(t(`${NS}.exemptRequired`))
    return
  }
  exemptDialog.saving = true
  try {
    await createExemption({
      instrumentId: Number(exemptDialog.instrumentNo),
      reason: exemptDialog.reason,
      validTo: exemptDialog.validTo || undefined,
    })
    ElMessage.success(t('common.message.saveSuccess'))
    exemptDialog.visible = false
    await openExemptions()
    await load()
  } catch {
    /* http 已提示 */
  } finally {
    exemptDialog.saving = false
  }
}

async function cancelRow(row: MetrologyExemptionRow) {
  await cancelExemption(row.id)
  ElMessage.success(t('common.message.saveSuccess'))
  await openExemptions()
  await load()
}

onMounted(() => {
  void load()
})
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="loading">
    <template #actions>
      <el-button v-permission="'asset:metrologyAlert:send'" type="primary" @click="sendAll">
        {{ t(`${NS}.action.sendAll`) }}
      </el-button>
      <el-button v-permission="'asset:metrologyAlert:edit'" @click="openExemptions">
        {{ t(`${NS}.action.exemptions`) }}
      </el-button>
      <el-button v-permission="'asset:metrologyInstrument:verify'" @click="doEnforce">
        {{ t(`${NS}.action.enforce`) }}
      </el-button>
      <el-button v-permission="'asset:metrologyAlert:export'" @click="exportMetrologyAlerts({ threshold })">
        {{ t('common.action.export') }}
      </el-button>
    </template>

    <template #searchBar>
      <div class="mt-stats">
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.qualified`) }}</span>
          <span class="mt-stat-value">{{ summary?.qualified ?? '-' }}</span>
        </div>
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.near`) }}</span>
          <span class="mt-stat-value warn">{{ summary?.near ?? '-' }}</span>
        </div>
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.overdue`) }}</span>
          <span class="mt-stat-value danger">{{ summary?.overdue ?? '-' }}</span>
        </div>
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.strongOverdue`) }}</span>
          <span class="mt-stat-value danger">{{ summary?.strongOverdue ?? '-' }}</span>
        </div>
        <div class="mt-stat">
          <span class="mt-stat-label">{{ t(`${NS}.stat.stopped`) }}</span>
          <span class="mt-stat-value">{{ summary?.stopped ?? '-' }}</span>
        </div>
      </div>
      <div class="mt-filter">
        <span class="mt-filter-label">{{ t(`${NS}.threshold`) }}</span>
        <el-select v-model="threshold" style="width: 130px" @change="load">
          <el-option :label="t(`${NS}.threshold7`)" :value="7" />
          <el-option :label="t(`${NS}.threshold30`)" :value="30" />
          <el-option :label="t(`${NS}.threshold60`)" :value="60" />
          <el-option :label="t(`${NS}.threshold90`)" :value="90" />
        </el-select>
      </div>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="onSearch" @reset="onReset" />
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="filtered"
        :loading="loading"
        :show-pagination="false"
        row-key="id"
      >
        <template #days="{ row }">
          <span :class="row.days < 0 ? 'mt-danger' : row.days <= 7 ? 'mt-warn' : ''">
            {{ row.days }}
          </span>
        </template>
        <template #level="{ row }">
          <el-tag size="small" :type="row.level === 'critical' ? 'danger' : row.level === 'high' ? 'warning' : 'info'">
            {{ t(`${NS}.level.${row.level}`) }}
          </el-tag>
        </template>
        <template #mandatory="{ row }">
          <el-tag v-if="row.mandatory" size="small" type="danger">{{ t(`${NS}.strong`) }}</el-tag>
          <span v-else>-</span>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k: string) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
        <template #cardFooter="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(k: string) => onRowAction(k, row)" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog v-model="exemptDialog.visible" :title="t(`${NS}.action.exempt`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.instrument`)" required>
        <RemoteSelect v-model="exemptDialog.instrumentNo" :fetch="fetchInstruments" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.reason`)" required>
        <el-input v-model="exemptDialog.reason" type="textarea" :rows="2" :maxlength="300" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.validTo`)">
        <el-date-picker v-model="exemptDialog.validTo" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="exemptDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="exemptDialog.saving" @click="submitExemption">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="exemptDrawer.visible" :title="t(`${NS}.action.exemptions`)" size="var(--bs-layout-drawer-md)">
    <div v-loading="exemptDrawer.loading">
      <el-empty v-if="!exemptDrawer.rows.length" :description="t(`${NS}.noExemptions`)" />
      <el-table v-else :data="exemptDrawer.rows" size="small" border>
        <el-table-column prop="exemptionNo" :label="t(`${NS}.field.exemptionNo`)" min-width="140" />
        <el-table-column prop="instrumentId" :label="t(`${NS}.field.instrumentId`)" width="100" />
        <el-table-column prop="reason" :label="t(`${NS}.field.reason`)" min-width="180" show-overflow-tooltip />
        <el-table-column prop="validTo" :label="t(`${NS}.field.validTo`)" width="110" />
        <el-table-column prop="approvedBy" :label="t(`${NS}.field.approvedBy`)" width="100" />
        <el-table-column :label="t('common.action.operate')" width="90">
          <template #default="{ row }">
            <el-button link type="danger" size="small" @click="cancelRow(row)">
              {{ t(`${NS}.cancel`) }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </el-drawer>
</template>

<style scoped>
.mt-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  margin-bottom: 12px;
}
.mt-stat {
  min-width: 110px;
  padding: 8px 12px;
  border: 1px solid var(--bs-color-border-default);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}
.mt-stat-label {
  display: block;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
}
.mt-stat-value {
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 600;
}
.mt-stat-value.warn {
  color: var(--bs-color-semantic-warning);
}
.mt-stat-value.danger {
  color: var(--bs-color-semantic-danger);
}
.mt-filter {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.mt-filter-label {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}
.mt-danger {
  color: var(--bs-color-semantic-danger);
  font-weight: 600;
}
.mt-warn {
  color: var(--bs-color-semantic-warning);
  font-weight: 600;
}
</style>
