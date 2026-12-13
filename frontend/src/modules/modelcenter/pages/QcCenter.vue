<script setup lang="ts">
/**
 * 数据质量（模型中心 0.39.0）。
 *
 * 三个页签：
 * - **扫描留痕**（`GET /modelcenter/qc/scan-log`）：`mc_scan_log` 是只追加表，**没有任何改删入口**；
 *   同一 `(kind, ref_no, due_date)` 跑两次扫描只留一条。
 * - **悬空引用** / **重复行**：只读诊断，不清洗、不合并（置空悬空引用可能等于放宽权限）。
 *
 * 「当前风险」是**现算**口径（与留痕无关），每条带处理页链接；
 * 扫描类型词用服务端下发的 `kindText`，只有 `severity`（服务端无标签）走 i18n。
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/common/PageHeader.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import KpiTile from '@/modules/modelcenter/components/KpiTile.vue'
import SectionCard from '@/modules/modelcenter/components/SectionCard.vue'
import OrphanTable from '@/modules/modelcenter/components/OrphanTable.vue'
import DuplicateGroupTable from '@/modules/modelcenter/components/DuplicateGroupTable.vue'
import { useListPage } from '@/composables/useListPage'
import {
  getQcDuplicates,
  getQcOrphans,
  getQcSummary,
  listScanLog,
  runScan,
} from '@/api/modelcenter'
import type { McDuplicates, McOrphans, McQcSummary, McScanLogRow, McScanResult } from '@/api/types'

defineOptions({ name: 'QcCenter' })

const { t } = useI18n()

type TabKey = 'scanLog' | 'orphans' | 'duplicates'
const tab = ref<TabKey>('scanLog')

const summary = ref<McQcSummary | null>(null)
const summaryLoading = ref(false)
const summaryFailed = ref(false)

const orphans = ref<McOrphans | null>(null)
const orphanCode = ref('')
const orphanLoading = ref(false)
const orphanLoaded = ref(false)

const duplicates = ref<McDuplicates | null>(null)
const dupCode = ref('')
const dupLoading = ref(false)
const dupLoaded = ref(false)

const scanning = ref(false)
const scanResult = ref<McScanResult | null>(null)

const searchModel = ref<Record<string, unknown>>({ q: '', kind: '' })

const unitCount = computed(() => t('modelcenter.common.unitCount'))

/** 六类扫描类型来自服务端（`live` 恒为全部六类），前端不复制一份词表 */
const kindOptions = computed(() =>
  (summary.value?.live ?? []).map((r) => ({ label: r.kindText || r.kind, value: r.kind })),
)

const searchFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'modelcenter.qc.scanLog.searchLabel',
    placeholderKey: 'modelcenter.qc.scanLog.searchPlaceholder',
    width: 240,
  },
  {
    key: 'kind',
    labelKey: 'modelcenter.qc.scanLog.kind',
    type: 'select',
    width: 180,
    options: kindOptions.value,
  },
])

const columns: ListColumn[] = [
  { prop: 'kind', labelKey: 'modelcenter.qc.scanLog.kind', width: 130, slot: 'kind' },
  { prop: 'severity', labelKey: 'modelcenter.qc.scanLog.severity', width: 110, slot: 'severity', sortable: 'severity' },
  { prop: 'refNo', labelKey: 'modelcenter.qc.scanLog.refNo', width: 160, showOverflowTooltip: true },
  { prop: 'refTable', labelKey: 'modelcenter.qc.scanLog.refTable', width: 170, showOverflowTooltip: true },
  { prop: 'dueDate', labelKey: 'modelcenter.qc.scanLog.dueDate', width: 120, sortable: 'due_date' },
  { prop: 'scanDate', labelKey: 'modelcenter.qc.scanLog.scanDate', width: 120, sortable: 'scan_date' },
  { prop: 'title', labelKey: 'modelcenter.qc.scanLog.findingTitle', minWidth: 220, showOverflowTooltip: true },
  { prop: 'detail', labelKey: 'modelcenter.qc.scanLog.detail', minWidth: 220, showOverflowTooltip: true },
  { prop: 'createTime', labelKey: 'modelcenter.qc.scanLog.createTime', width: 170, sortable: 'create_time' },
]

const resultColumns: ListColumn[] = [
  { prop: 'kindText', labelKey: 'modelcenter.qc.scanLog.kind', minWidth: 160 },
  { prop: 'found', labelKey: 'modelcenter.qc.scan.found', width: 110, align: 'right' },
  { prop: 'created', labelKey: 'modelcenter.qc.scan.created', width: 110, align: 'right' },
  { prop: 'skipped', labelKey: 'modelcenter.qc.scan.skipped', width: 130, align: 'right' },
]

const list = useListPage<McScanLogRow>({
  fetch: async (params) => {
    const data = await listScanLog({
      ...params,
      q: searchModel.value.q || undefined,
      filters: { kind: searchModel.value.kind || undefined },
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
})

const resultRows = computed(() => {
  const byKind = scanResult.value?.byKind ?? {}
  return Object.entries(byKind).map(([kind, row]) => ({
    kind,
    kindText: kindOptions.value.find((o) => o.value === kind)?.label ?? kind,
    found: row.found,
    created: row.created,
    skipped: row.skipped,
  }))
})

function severityLabel(severity: string): string {
  const key = severity === 'critical' ? 'critical' : 'warn'
  return t(`modelcenter.qc.severity.${key}`)
}

function severityType(severity: string): 'danger' | 'warning' {
  return severity === 'critical' ? 'danger' : 'warning'
}

async function loadSummary() {
  summaryLoading.value = true
  summaryFailed.value = false
  try {
    summary.value = await getQcSummary()
  } catch {
    summaryFailed.value = true
  } finally {
    summaryLoading.value = false
  }
}

async function loadOrphans() {
  orphanLoading.value = true
  try {
    orphans.value = await getQcOrphans(orphanCode.value || undefined)
    orphanLoaded.value = true
  } catch {
    /* http notifies */
  } finally {
    orphanLoading.value = false
  }
}

async function loadDuplicates() {
  dupLoading.value = true
  try {
    duplicates.value = await getQcDuplicates(dupCode.value || undefined)
    dupLoaded.value = true
  } catch {
    /* http notifies */
  } finally {
    dupLoading.value = false
  }
}

function onTabChange(name: string | number) {
  const key = String(name) as TabKey
  tab.value = key
  if (key === 'orphans' && !orphanLoaded.value) void loadOrphans()
  if (key === 'duplicates' && !dupLoaded.value) void loadDuplicates()
}

function onOrphanSelect(code: string) {
  orphanCode.value = code
  void loadOrphans()
}

function onDuplicateSelect(code: string) {
  dupCode.value = code
  void loadDuplicates()
}

function onReset() {
  searchModel.value = { q: '', kind: '' }
  list.reset()
}

async function doScan() {
  try {
    await ElMessageBox.confirm(t('modelcenter.qc.scan.confirm'), t('modelcenter.qc.scan.action'), {
      type: 'warning',
    })
  } catch {
    return
  }
  scanning.value = true
  try {
    scanResult.value = await runScan([])
    ElMessage.success(t('modelcenter.qc.scan.done'))
    await loadSummary()
    list.refresh()
    if (orphanLoaded.value) await loadOrphans()
    if (dupLoaded.value) await loadDuplicates()
  } catch {
    /* http notifies */
  } finally {
    scanning.value = false
  }
}

onMounted(() => {
  void loadSummary()
})
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <PageHeader :title="t('modelcenter.qc.title')">
      <template #actions>
        <el-button :loading="summaryLoading" @click="loadSummary(); list.refresh()">
          {{ t('modelcenter.common.refresh') }}
        </el-button>
        <el-button v-permission="'modelcenter:qc:scan'" type="primary" :loading="scanning" @click="doScan">
          {{ t('modelcenter.qc.scan.action') }}
        </el-button>
      </template>
    </PageHeader>

    <el-alert v-if="summaryFailed" type="error" :closable="false" :title="t('modelcenter.common.loadFailed')" />

    <SectionCard :title="t('modelcenter.qc.live.title')">
      <div class="qc-kpi-grid">
        <KpiTile
          :label="t('modelcenter.qc.scanLog.total')"
          :value="summary?.scanLog.total ?? 0"
          :unit="unitCount"
        />
        <KpiTile :label="t('modelcenter.qc.scanLog.lastScanDate')" :value="summary?.scanLog.lastScanDate || '-'" />
        <KpiTile
          :label="t('modelcenter.qc.live.total')"
          :value="summary?.liveTotal ?? 0"
          :unit="unitCount"
          :tone="(summary?.liveTotal ?? 0) > 0 ? 'warning' : 'success'"
        />
        <KpiTile
          :label="t('modelcenter.qc.orphans.total')"
          :value="summary?.orphans.total ?? 0"
          :unit="unitCount"
          :tone="(summary?.orphans.total ?? 0) > 0 ? 'warning' : 'success'"
        />
        <KpiTile
          :label="t('modelcenter.qc.duplicates.total')"
          :value="summary?.duplicates.total ?? 0"
          :unit="unitCount"
          :tone="(summary?.duplicates.total ?? 0) > 0 ? 'warning' : 'success'"
        />
      </div>

      <div v-if="!summary?.live.length" class="qc-empty">{{ t('modelcenter.common.noData') }}</div>
      <div v-for="risk in summary?.live ?? []" :key="risk.kind" class="qc-risk-row">
        <span class="qc-risk-label">{{ risk.kindText || risk.kind }}</span>
        <span class="qc-risk-count">{{ risk.count }}</span>
        <router-link v-if="risk.link" class="qc-risk-link" :to="risk.link">
          {{ t('modelcenter.qc.live.handle') }}
        </router-link>
      </div>
    </SectionCard>

    <SectionCard v-if="scanResult" :title="t('modelcenter.qc.scan.result')" :hint="scanResult.scanDate">
      <div class="qc-kpi-grid">
        <KpiTile :label="t('modelcenter.qc.scan.created')" :value="scanResult.created" :unit="unitCount" tone="success" />
        <KpiTile :label="t('modelcenter.qc.scan.skipped')" :value="scanResult.skipped" :unit="unitCount" />
        <KpiTile :label="t('modelcenter.qc.scan.notified')" :value="scanResult.notified" :unit="unitCount" />
      </div>
      <ListTable :columns="resultColumns" :data="resultRows" :show-pagination="false" height="260" />
    </SectionCard>

    <el-card shadow="never" class="qc-tabs-card">
      <el-tabs :model-value="tab" @tab-change="onTabChange">
        <el-tab-pane :label="t('modelcenter.qc.scanLog.title')" name="scanLog">
          <div class="qc-pane">
            <el-alert type="info" :closable="false" :title="t('modelcenter.qc.scanLog.readOnlyTip')" />
            <SearchBar v-model="searchModel" :fields="searchFields" @search="list.search()" @reset="onReset" />
            <ListTable
              :columns="columns"
              :data="list.items.value"
              :loading="list.loading.value"
              :total="list.total.value"
              :page="Number(list.query.page)"
              :size="Number(list.query.size)"
              row-key="id"
              height="520"
              @update:page="list.setPage"
              @update:size="list.setSize"
              @sort-change="list.onSortChange"
            >
              <template #kind="{ row }">{{ row.kindText || row.kind }}</template>
              <template #severity="{ row }">
                <el-tag :type="severityType(row.severity)" size="small" effect="light" round>
                  {{ severityLabel(row.severity) }}
                </el-tag>
              </template>
            </ListTable>
          </div>
        </el-tab-pane>

        <el-tab-pane :label="t('modelcenter.qc.orphans.title')" name="orphans">
          <div class="qc-pane">
            <OrphanTable
              :data="orphans"
              :loading="orphanLoading"
              :code="orphanCode"
              @select="onOrphanSelect"
            />
          </div>
        </el-tab-pane>

        <el-tab-pane :label="t('modelcenter.qc.duplicates.title')" name="duplicates">
          <div class="qc-pane">
            <DuplicateGroupTable
              :data="duplicates"
              :loading="dupLoading"
              :code="dupCode"
              @select="onDuplicateSelect"
            />
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-card>
  </div>
</template>

<style scoped>
.qc-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: var(--bs-space-3);
}

.qc-empty {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.qc-risk-row {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-sm);
}

.qc-risk-label {
  flex: 1;
  min-width: 0;
  color: var(--bs-color-fg-secondary);
}

.qc-risk-count {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.qc-risk-link {
  color: var(--bs-color-fg-link);
}

.qc-tabs-card {
  flex-shrink: 0;
}

.qc-pane {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
  min-width: 0;
}
</style>
