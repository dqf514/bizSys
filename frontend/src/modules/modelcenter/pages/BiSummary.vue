<script setup lang="ts">
/**
 * 运营总览（模型中心 0.39.0）。
 *
 * - `GET /modelcenter/bi/summary`：项目 / 工单 / 质量 / 资产与风险 / 交付发运 / 成本 / 扫描留痕七块。
 * - `GET /modelcenter/bi/cost` + `POST /modelcenter/bi/cost/recalc`：项目成本归集明细与幂等重算。
 *
 * 状态词、风险类型词、合格率口径全部由服务端下发，前端不复制一份中文词表；
 * 「当前风险」是**现算**口径（与扫描留痕无关），每条带处理页链接。
 * 重算只补齐缺失的成本行（工单占位 / 外协验收 / 已批准报价基线），**不覆盖人工核过价的金额**。
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/common/PageHeader.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import KpiTile from '@/modules/modelcenter/components/KpiTile.vue'
import StatusBars from '@/modules/modelcenter/components/StatusBars.vue'
import CostBreakdown from '@/modules/modelcenter/components/CostBreakdown.vue'
import SectionCard from '@/modules/modelcenter/components/SectionCard.vue'
import { useDictOptions } from '@/composables/useDict'
import { getBiCost, getBiSummary, recalcCost } from '@/api/modelcenter'
import type { McBiCost, McBiSummary, McCostProjectRow, McRecalcItem, McRecalcResult } from '@/api/types'

defineOptions({ name: 'BiSummary' })

const { t } = useI18n()
const costTypeDict = useDictOptions('mc_cost_type')
const sourceTypeDict = useDictOptions('mc_cost_source')

const loading = ref(false)
const data = ref<McBiSummary | null>(null)
const failed = ref(false)

const costLoading = ref(false)
const costFailed = ref(false)
const cost = ref<McBiCost | null>(null)
const costProjectId = ref<number | undefined>(undefined)
const costProjects = ref<{ projectId: number; projectNo: string; projectName: string }[]>([])
const recalcing = ref(false)
const recalcResult = ref<McRecalcResult | null>(null)

const empty = computed(() => t('modelcenter.common.noData'))
const unitCount = computed(() => t('modelcenter.common.unitCount'))
const unitPercent = computed(() => t('modelcenter.common.unitPercent'))
const unitYuan = computed(() => t('modelcenter.common.unitYuan'))

const projectOptions = computed(() => [
  { label: t('common.action.all'), value: 0 },
  ...costProjects.value.map((p) => ({ label: `${p.projectNo} ${p.projectName}`, value: p.projectId })),
])

const costColumns: ListColumn[] = [
  { prop: 'projectNo', labelKey: 'modelcenter.cost.projectNo', width: 150, showOverflowTooltip: true },
  { prop: 'projectName', labelKey: 'modelcenter.cost.projectName', minWidth: 180, showOverflowTooltip: true },
  { prop: 'status', labelKey: 'modelcenter.cost.status', width: 120, slot: 'status' },
  { prop: 'baseline', labelKey: 'modelcenter.cost.baseline', width: 140, align: 'right', slot: 'baseline' },
  { prop: 'actual', labelKey: 'modelcenter.cost.actual', width: 140, align: 'right', slot: 'actual' },
  { prop: 'total', labelKey: 'modelcenter.cost.total', width: 140, align: 'right', slot: 'total' },
]

// 按期间：基线与实际分列（FB202612150009——服务端已不再把预算与实际混加）
const periodColumns: ListColumn[] = [
  { prop: 'period', labelKey: 'modelcenter.cost.period', minWidth: 120 },
  { prop: 'baseline', labelKey: 'modelcenter.cost.baseline', width: 150, align: 'right', slot: 'baseline' },
  { prop: 'actual', labelKey: 'modelcenter.cost.actual', width: 150, align: 'right', slot: 'actual' },
]

const recalcColumns: ListColumn[] = [
  { prop: 'projectNo', labelKey: 'modelcenter.cost.projectNo', width: 150, showOverflowTooltip: true },
  { prop: 'sourceType', labelKey: 'modelcenter.cost.sourceType', width: 140, slot: 'sourceType' },
  { prop: 'sourceNo', labelKey: 'modelcenter.cost.sourceNo', minWidth: 160, showOverflowTooltip: true },
  { prop: 'costType', labelKey: 'modelcenter.cost.costType', width: 140, slot: 'costType' },
  { prop: 'amount', labelKey: 'modelcenter.cost.amount', width: 140, align: 'right', slot: 'amount' },
  { prop: 'action', labelKey: 'modelcenter.cost.action', width: 110, slot: 'action' },
]

function fmt(value: number | undefined | null): string {
  return (Number(value) || 0).toFixed(2)
}

function dictLabel(opts: { label: string; value: string }[], code: string): string {
  return opts.find((o) => o.value === code)?.label ?? code
}

function actionType(action: string): 'success' | 'warning' | 'info' {
  if (action === 'created') return 'success'
  if (action === 'updated') return 'warning'
  return 'info'
}

async function load() {
  loading.value = true
  failed.value = false
  try {
    data.value = await getBiSummary()
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

async function loadCost() {
  costLoading.value = true
  costFailed.value = false
  try {
    const res = await getBiCost(costProjectId.value)
    cost.value = res
    if (!costProjectId.value && !costProjects.value.length) {
      costProjects.value = res.items.map((r: McCostProjectRow) => ({
        projectId: r.projectId,
        projectNo: r.projectNo,
        projectName: r.projectName,
      }))
    }
  } catch {
    costFailed.value = true
  } finally {
    costLoading.value = false
  }
}

function onCostProjectChange(value: number | string) {
  costProjectId.value = Number(value) || undefined
  loadCost()
}

async function doRecalc() {
  try {
    await ElMessageBox.confirm(t('modelcenter.cost.recalcConfirm'), t('modelcenter.cost.recalc'), {
      type: 'warning',
    })
  } catch {
    return
  }
  recalcing.value = true
  try {
    recalcResult.value = await recalcCost(costProjectId.value)
    ElMessage.success(t('modelcenter.cost.recalcDone'))
    await Promise.all([load(), loadCost()])
  } catch {
    /* 失败提示由 http 拦截器统一弹出（业务错误码已带文案），这里只复位按钮 */
  } finally {
    recalcing.value = false
  }
}

function recalcItems(): McRecalcItem[] {
  return recalcResult.value?.items ?? []
}

onMounted(() => {
  load()
  loadCost()
})
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <PageHeader :title="t('modelcenter.bi.title')">
      <template #actions>
        <el-button :loading="loading || costLoading" @click="load(); loadCost()">
          {{ t('modelcenter.common.refresh') }}
        </el-button>
      </template>
    </PageHeader>

    <el-alert v-if="failed || costFailed" type="error" :closable="false" :title="t('modelcenter.common.loadFailed')" />

    <div v-if="data" class="mc-meta">{{ t('modelcenter.common.asOf') }}: {{ data.asOf || '-' }}</div>

    <SectionCard :title="t('modelcenter.bi.project.title')">
      <div class="mc-kpi-grid">
        <KpiTile :label="t('modelcenter.bi.project.total')" :value="data?.project.total ?? 0" :unit="unitCount" />
        <KpiTile :label="t('modelcenter.bi.project.open')" :value="data?.project.open ?? 0" :unit="unitCount" />
      </div>
      <div class="mc-sub-title">{{ t('modelcenter.bi.project.byStatus') }}</div>
      <StatusBars :rows="data?.project.byStatus ?? []" :empty-text="empty" :unit="unitCount" />
    </SectionCard>

    <SectionCard :title="t('modelcenter.bi.workOrder.title')">
      <div class="mc-kpi-grid">
        <KpiTile :label="t('modelcenter.bi.workOrder.total')" :value="data?.workOrder.total ?? 0" :unit="unitCount" />
        <KpiTile
          :label="t('modelcenter.bi.workOrder.done')"
          :value="data?.workOrder.done ?? 0"
          :unit="unitCount"
          tone="success"
        />
        <KpiTile
          :label="t('modelcenter.bi.workOrder.doneRate')"
          :value="data?.workOrder.doneRate ?? 0"
          :unit="unitPercent"
        />
      </div>
      <div class="mc-sub-title">{{ t('modelcenter.bi.workOrder.byStatus') }}</div>
      <StatusBars :rows="data?.workOrder.byStatus ?? []" :empty-text="empty" :unit="unitCount" />
    </SectionCard>

    <SectionCard :title="t('modelcenter.bi.quality.title')">
      <div class="mc-kpi-grid">
        <KpiTile
          :label="t('modelcenter.bi.quality.inspections')"
          :value="data?.quality.inspections ?? 0"
          :unit="unitCount"
        />
        <KpiTile :label="t('modelcenter.bi.quality.judged')" :value="data?.quality.judged ?? 0" :unit="unitCount" />
        <KpiTile
          :label="t('modelcenter.bi.quality.pass')"
          :value="data?.quality.pass ?? 0"
          :unit="unitCount"
          tone="success"
        />
        <KpiTile
          :label="t('modelcenter.bi.quality.fail')"
          :value="data?.quality.fail ?? 0"
          :unit="unitCount"
          tone="danger"
        />
        <KpiTile
          :label="t('modelcenter.bi.quality.passRate')"
          :value="data?.quality.passRate ?? 0"
          :unit="unitPercent"
        />
        <KpiTile
          :label="t('modelcenter.bi.quality.ncrOpen')"
          :value="data?.quality.ncrOpen ?? 0"
          :unit="unitCount"
          tone="warning"
        />
        <KpiTile
          :label="t('modelcenter.bi.quality.capaOpen')"
          :value="data?.quality.capaOpen ?? 0"
          :unit="unitCount"
          tone="warning"
        />
        <KpiTile
          :label="t('modelcenter.bi.quality.capaOverdue')"
          :value="data?.quality.capaOverdue ?? 0"
          :unit="unitCount"
          tone="danger"
        />
        <KpiTile :label="t('modelcenter.bi.quality.audits')" :value="data?.quality.audits ?? 0" :unit="unitCount" />
      </div>
    </SectionCard>

    <SectionCard :title="t('modelcenter.bi.asset.title')">
      <div class="mc-kpi-grid">
        <KpiTile :label="t('modelcenter.bi.asset.maintOrders')" :value="data?.asset.maintOrders ?? 0" :unit="unitCount" />
        <KpiTile
          :label="t('modelcenter.bi.asset.turntableJobs')"
          :value="data?.asset.turntableJobs ?? 0"
          :unit="unitCount"
        />
        <KpiTile
          :label="t('modelcenter.bi.asset.liveTotal')"
          :value="data?.asset.liveTotal ?? 0"
          :unit="unitCount"
          :tone="(data?.asset.liveTotal ?? 0) > 0 ? 'warning' : 'success'"
        />
      </div>
      <div class="mc-sub-title">{{ t('modelcenter.bi.asset.live') }}</div>
      <div v-if="!data?.asset.live.length" class="mc-empty">{{ empty }}</div>
      <div v-for="risk in data?.asset.live ?? []" :key="risk.kind" class="mc-risk-row">
        <span class="mc-risk-label">{{ risk.kindText || risk.kind }}</span>
        <span class="mc-risk-count">{{ risk.count }}</span>
        <router-link v-if="risk.link" class="mc-risk-link" :to="risk.link">
          {{ t('modelcenter.bi.asset.handle') }}
        </router-link>
      </div>
    </SectionCard>

    <SectionCard :title="t('modelcenter.bi.delivery.title')">
      <div class="mc-kpi-grid">
        <KpiTile :label="t('modelcenter.bi.delivery.total')" :value="data?.delivery.total ?? 0" :unit="unitCount" />
        <KpiTile
          :label="t('modelcenter.bi.delivery.signed')"
          :value="data?.delivery.signed ?? 0"
          :unit="unitCount"
          tone="success"
        />
        <KpiTile
          :label="t('modelcenter.bi.delivery.awaitingSign')"
          :value="data?.delivery.awaitingSign ?? 0"
          :unit="unitCount"
          tone="warning"
        />
      </div>
      <div class="mc-sub-title">{{ t('modelcenter.bi.delivery.byStatus') }}</div>
      <StatusBars :rows="data?.delivery.byStatus ?? []" :empty-text="empty" :unit="unitCount" />
    </SectionCard>

    <SectionCard :title="t('modelcenter.bi.cost.title')">
      <CostBreakdown :totals="data?.cost ?? null" />
    </SectionCard>

    <SectionCard :title="t('modelcenter.cost.title')" :hint="unitYuan">
      <template #extra>
        <span class="mc-filter-label">{{ t('modelcenter.cost.filterProject') }}</span>
        <el-select :model-value="costProjectId ?? 0" style="width: 300px" @update:model-value="onCostProjectChange">
          <el-option v-for="opt in projectOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
        <el-button
          v-permission="'project:cost:recalc'"
          type="primary"
          :loading="recalcing"
          @click="doRecalc"
        >
          {{ t('modelcenter.cost.recalc') }}
        </el-button>
      </template>

      <ListTable
        :columns="costColumns"
        :data="cost?.items ?? []"
        :loading="costLoading"
        :show-pagination="false"
        height="360"
      >
        <template #status="{ row }">
          <el-tag size="small" effect="light" round>{{ row.statusText || row.status }}</el-tag>
        </template>
        <template #baseline="{ row }">{{ fmt(row.baseline) }}</template>
        <template #actual="{ row }">{{ fmt(row.actual) }}</template>
        <template #total="{ row }">{{ fmt(row.total) }}</template>
      </ListTable>

      <div class="mc-sub-title">{{ t('modelcenter.cost.byPeriod') }}</div>
      <ListTable
        :columns="periodColumns"
        :data="cost?.byPeriod ?? []"
        :loading="costLoading"
        :show-pagination="false"
        height="260"
      >
        <template #baseline="{ row }">{{ fmt(row.baseline) }}</template>
        <template #actual="{ row }">{{ fmt(row.actual) }}</template>
      </ListTable>

      <template v-if="recalcResult" #footer>
        <div class="mc-recalc">
          <div class="mc-sub-title">{{ t('modelcenter.cost.result') }}</div>
          <div class="mc-kpi-grid">
            <KpiTile
              :label="t('modelcenter.cost.projectCount')"
              :value="recalcResult.projectCount"
              :unit="unitCount"
            />
            <KpiTile :label="t('modelcenter.cost.created')" :value="recalcResult.created" :unit="unitCount" tone="success" />
            <KpiTile :label="t('modelcenter.cost.updated')" :value="recalcResult.updated" :unit="unitCount" tone="warning" />
            <KpiTile :label="t('modelcenter.cost.skipped')" :value="recalcResult.skipped" :unit="unitCount" />
          </div>
          <el-alert
            v-if="recalcResult.truncated"
            type="warning"
            :closable="false"
            :title="t('modelcenter.cost.truncated')"
          />
          <ListTable :columns="recalcColumns" :data="recalcItems()" :show-pagination="false" height="300">
            <template #sourceType="{ row }">{{ dictLabel(sourceTypeDict.opts.value, row.sourceType) }}</template>
            <template #costType="{ row }">{{ dictLabel(costTypeDict.opts.value, row.costType) }}</template>
            <template #amount="{ row }">{{ fmt(row.amount) }}</template>
            <template #action="{ row }">
              <el-tag :type="actionType(row.action)" size="small" effect="light" round>{{ row.action }}</el-tag>
            </template>
          </ListTable>
        </div>
      </template>
    </SectionCard>

    <SectionCard :title="t('modelcenter.bi.scan.title')">
      <div class="mc-kpi-grid">
        <KpiTile :label="t('modelcenter.bi.scan.lastScanDate')" :value="data?.scan.lastScanDate || '-'" />
        <KpiTile :label="t('modelcenter.bi.scan.logTotal')" :value="data?.scan.logTotal ?? 0" :unit="unitCount" />
      </div>
    </SectionCard>
  </div>
</template>

<style scoped>
.mc-meta {
  flex-shrink: 0;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.mc-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: var(--bs-space-3);
}

.mc-sub-title {
  font-weight: 600;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}

.mc-empty {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.mc-risk-row {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-sm);
}

.mc-risk-label {
  flex: 1;
  min-width: 0;
  color: var(--bs-color-fg-secondary);
}

.mc-risk-count {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.mc-risk-link {
  color: var(--bs-color-fg-link);
}

.mc-filter-label {
  margin-right: var(--bs-space-2);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}

.mc-recalc {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}
</style>
