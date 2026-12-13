<script setup lang="ts">
/**
 * 质量体系看板（模型中心 0.39.0，`GET /modelcenter/views/quality`）。
 *
 * 检验 / NCR / CAPA / 内审 / 受控文件 / 质量 KPI 六块，只读。
 * 检验类型、严重度、处置方式、状态的中文标签全部由服务端下发（`typeText` / `severityText` /
 * `dispositionText` / `statusText`），前端不复制一份词表 —— 否则状态词会与后端漂移。
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import PageHeader from '@/components/common/PageHeader.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import KpiTile from '@/modules/modelcenter/components/KpiTile.vue'
import StatusBars from '@/modules/modelcenter/components/StatusBars.vue'
import SectionCard from '@/modules/modelcenter/components/SectionCard.vue'
import { getQualityView } from '@/api/modelcenter'
import type { McQualityView, McStatusRow } from '@/api/types'

defineOptions({ name: 'QualityView' })

const { t } = useI18n()

const loading = ref(false)
const failed = ref(false)
const data = ref<McQualityView | null>(null)

const empty = computed(() => t('modelcenter.common.noData'))
const unitCount = computed(() => t('modelcenter.common.unitCount'))
const unitPercent = computed(() => t('modelcenter.common.unitPercent'))

const byTypeColumns: ListColumn[] = [
  { prop: 'type', labelKey: 'modelcenter.quality.inspection.type', minWidth: 160, slot: 'type' },
  { prop: 'total', labelKey: 'modelcenter.quality.inspection.total', width: 110, align: 'right' },
  { prop: 'pass', labelKey: 'modelcenter.quality.inspection.pass', width: 110, align: 'right' },
  { prop: 'fail', labelKey: 'modelcenter.quality.inspection.fail', width: 110, align: 'right' },
  { prop: 'passRate', labelKey: 'modelcenter.quality.inspection.passRate', width: 120, align: 'right', slot: 'passRate' },
]

const kpiColumns: ListColumn[] = [
  { prop: 'kpiCode', labelKey: 'modelcenter.quality.kpi.code', width: 150, showOverflowTooltip: true },
  { prop: 'kpiName', labelKey: 'modelcenter.quality.kpi.name', minWidth: 180, showOverflowTooltip: true },
  { prop: 'period', labelKey: 'modelcenter.quality.kpi.period', width: 120 },
  { prop: 'target', labelKey: 'modelcenter.quality.kpi.target', width: 110, align: 'right' },
  { prop: 'actual', labelKey: 'modelcenter.quality.kpi.actual', width: 110, align: 'right' },
  { prop: 'unit', labelKey: 'modelcenter.quality.kpi.unit', width: 100 },
  { prop: 'owner', labelKey: 'modelcenter.quality.kpi.owner', width: 130, showOverflowTooltip: true },
  { prop: 'status', labelKey: 'modelcenter.quality.kpi.status', width: 120, slot: 'status' },
]

/** 严重度 / 处置方式与状态分布同构，映射成同一套条形展示（标签仍用服务端下发的） */
const severityRows = computed<McStatusRow[]>(() =>
  (data.value?.ncr.bySeverity ?? []).map((r) => ({
    status: r.severity,
    statusText: r.severityText,
    count: r.count,
  })),
)

const dispositionRows = computed<McStatusRow[]>(() =>
  (data.value?.ncr.byDisposition ?? []).map((r) => ({
    status: r.disposition,
    statusText: r.dispositionText,
    count: r.count,
  })),
)

async function load() {
  loading.value = true
  failed.value = false
  try {
    data.value = await getQualityView()
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <PageHeader :title="t('modelcenter.quality.title')">
      <template #actions>
        <el-button :loading="loading" @click="load">{{ t('modelcenter.common.refresh') }}</el-button>
      </template>
    </PageHeader>

    <el-alert v-if="failed" type="error" :closable="false" :title="t('modelcenter.common.loadFailed')" />

    <div v-if="data" class="qv-meta">{{ t('modelcenter.common.asOf') }}: {{ data.asOf || '-' }}</div>

    <SectionCard :title="t('modelcenter.quality.inspection.title')">
      <div class="qv-kpi-grid">
        <KpiTile
          :label="t('modelcenter.quality.inspection.total')"
          :value="data?.inspection.total ?? 0"
          :unit="unitCount"
        />
        <KpiTile
          :label="t('modelcenter.quality.inspection.judged')"
          :value="data?.inspection.judged ?? 0"
          :unit="unitCount"
        />
        <KpiTile
          :label="t('modelcenter.quality.inspection.pass')"
          :value="data?.inspection.pass ?? 0"
          :unit="unitCount"
          tone="success"
        />
        <KpiTile
          :label="t('modelcenter.quality.inspection.fail')"
          :value="data?.inspection.fail ?? 0"
          :unit="unitCount"
          tone="danger"
        />
        <KpiTile
          :label="t('modelcenter.quality.inspection.passRate')"
          :value="data?.inspection.passRate ?? 0"
          :unit="unitPercent"
        />
      </div>
      <div class="qv-sub-title">{{ t('modelcenter.quality.inspection.byType') }}</div>
      <ListTable
        :columns="byTypeColumns"
        :data="data?.inspection.byType ?? []"
        :loading="loading"
        :show-pagination="false"
        height="300"
      >
        <template #type="{ row }">{{ row.typeText || row.type }}</template>
        <template #passRate="{ row }">{{ row.passRate }}%</template>
      </ListTable>
    </SectionCard>

    <SectionCard :title="t('modelcenter.quality.ncr.title')">
      <div class="qv-kpi-grid">
        <KpiTile :label="t('modelcenter.quality.ncr.total')" :value="data?.ncr.total ?? 0" :unit="unitCount" />
        <KpiTile
          :label="t('modelcenter.quality.ncr.open')"
          :value="data?.ncr.open ?? 0"
          :unit="unitCount"
          :tone="(data?.ncr.open ?? 0) > 0 ? 'warning' : 'success'"
        />
      </div>
      <div class="qv-bars-grid">
        <div>
          <div class="qv-sub-title">{{ t('modelcenter.quality.ncr.byStatus') }}</div>
          <StatusBars :rows="data?.ncr.byStatus ?? []" :empty-text="empty" :unit="unitCount" />
        </div>
        <div>
          <div class="qv-sub-title">{{ t('modelcenter.quality.ncr.bySeverity') }}</div>
          <StatusBars :rows="severityRows" :empty-text="empty" :unit="unitCount" />
        </div>
        <div>
          <div class="qv-sub-title">{{ t('modelcenter.quality.ncr.byDisposition') }}</div>
          <StatusBars :rows="dispositionRows" :empty-text="empty" :unit="unitCount" />
        </div>
      </div>
    </SectionCard>

    <SectionCard :title="t('modelcenter.quality.capa.title')">
      <div class="qv-kpi-grid">
        <KpiTile :label="t('modelcenter.quality.capa.total')" :value="data?.capa.total ?? 0" :unit="unitCount" />
        <KpiTile
          :label="t('modelcenter.quality.capa.open')"
          :value="data?.capa.open ?? 0"
          :unit="unitCount"
          :tone="(data?.capa.open ?? 0) > 0 ? 'warning' : 'success'"
        />
        <KpiTile
          :label="t('modelcenter.quality.capa.overdue')"
          :value="data?.capa.overdue ?? 0"
          :unit="unitCount"
          :tone="(data?.capa.overdue ?? 0) > 0 ? 'danger' : 'default'"
        />
      </div>
      <div class="qv-sub-title">{{ t('modelcenter.quality.capa.byStatus') }}</div>
      <StatusBars :rows="data?.capa.byStatus ?? []" :empty-text="empty" :unit="unitCount" />
    </SectionCard>

    <SectionCard :title="t('modelcenter.quality.audit.title')">
      <div class="qv-kpi-grid">
        <KpiTile :label="t('modelcenter.quality.audit.total')" :value="data?.audit.total ?? 0" :unit="unitCount" />
        <KpiTile :label="t('modelcenter.quality.audit.findings')" :value="data?.audit.findings ?? 0" :unit="unitCount" />
        <KpiTile
          :label="t('modelcenter.quality.audit.nonconformities')"
          :value="data?.audit.nonconformities ?? 0"
          :unit="unitCount"
          tone="warning"
        />
      </div>
      <div class="qv-sub-title">{{ t('modelcenter.quality.audit.byStatus') }}</div>
      <StatusBars :rows="data?.audit.byStatus ?? []" :empty-text="empty" :unit="unitCount" />
    </SectionCard>

    <SectionCard :title="t('modelcenter.quality.doc.title')">
      <div class="qv-kpi-grid">
        <KpiTile :label="t('modelcenter.quality.doc.total')" :value="data?.doc.total ?? 0" :unit="unitCount" />
        <KpiTile
          :label="t('modelcenter.quality.doc.approved')"
          :value="data?.doc.approved ?? 0"
          :unit="unitCount"
          tone="success"
        />
        <KpiTile
          :label="t('modelcenter.quality.doc.due')"
          :value="data?.doc.due ?? 0"
          :unit="unitCount"
          :tone="(data?.doc.due ?? 0) > 0 ? 'warning' : 'default'"
        />
      </div>
      <div class="qv-sub-title">{{ t('modelcenter.quality.doc.byStatus') }}</div>
      <StatusBars :rows="data?.doc.byStatus ?? []" :empty-text="empty" :unit="unitCount" />
    </SectionCard>

    <SectionCard :title="t('modelcenter.quality.kpi.title')">
      <ListTable :columns="kpiColumns" :data="data?.kpi ?? []" :loading="loading" :show-pagination="false" height="420">
        <template #status="{ row }">
          <el-tag size="small" effect="light" round>{{ row.statusText || row.status }}</el-tag>
        </template>
      </ListTable>
    </SectionCard>
  </div>
</template>

<style scoped>
.qv-meta {
  flex-shrink: 0;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.qv-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(168px, 1fr));
  gap: var(--bs-space-3);
}

.qv-sub-title {
  margin-bottom: var(--bs-space-2);
  font-weight: 600;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}

.qv-bars-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: var(--bs-space-3);
}
</style>
