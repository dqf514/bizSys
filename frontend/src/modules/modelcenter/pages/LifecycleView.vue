<script setup lang="ts">
/**
 * 项目全生命周期（模型中心 0.39.0，`GET /modelcenter/views/project-lifecycle`）。
 *
 * 一行一个项目：WBS 完成 / 评审闭环 / 成本 / 发运 / 结项 / 结项门禁同屏。
 * 门禁是**注册表**口径 —— 未注册的门禁不会出现在出参里（没有数据 ≠ 已通过）。
 *
 * 项目筛选下拉从**首次未筛选**的结果派生，不额外请求项目域（避免要求项目域权限）。
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import PageHeader from '@/components/common/PageHeader.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import { getProjectLifecycle } from '@/api/modelcenter'
import type { McLifecycleRow } from '@/api/types'

defineOptions({ name: 'LifecycleView' })

const { t } = useI18n()

const loading = ref(false)
const failed = ref(false)
const items = ref<McLifecycleRow[]>([])
const total = ref(0)
const projectId = ref<number | undefined>(undefined)
const allProjects = ref<{ projectId: number; projectNo: string; projectName: string }[]>([])

const projectOptions = computed(() => [
  { label: t('common.action.all'), value: 0 },
  ...allProjects.value.map((p) => ({ label: `${p.projectNo} ${p.projectName}`, value: p.projectId })),
])

const columns: ListColumn[] = [
  { prop: 'projectNo', labelKey: 'modelcenter.lifecycle.projectNo', width: 150, showOverflowTooltip: true },
  { prop: 'projectName', labelKey: 'modelcenter.lifecycle.projectName', minWidth: 180, showOverflowTooltip: true },
  { prop: 'status', labelKey: 'modelcenter.lifecycle.status', width: 120, slot: 'status' },
  { prop: 'progress', labelKey: 'modelcenter.lifecycle.progress', width: 130, slot: 'progress' },
  { prop: 'wbs', labelKey: 'modelcenter.lifecycle.wbs', width: 150, slot: 'wbs' },
  { prop: 'review', labelKey: 'modelcenter.lifecycle.review', width: 190, slot: 'review' },
  { prop: 'cost', labelKey: 'modelcenter.lifecycle.cost', width: 140, align: 'right', slot: 'cost' },
  { prop: 'shipment', labelKey: 'modelcenter.lifecycle.shipment', width: 130, slot: 'shipment' },
  { prop: 'closure', labelKey: 'modelcenter.lifecycle.closure', width: 180, slot: 'closure' },
  { prop: 'gates', labelKey: 'modelcenter.lifecycle.gates', minWidth: 240, slot: 'gates' },
]

async function load() {
  loading.value = true
  failed.value = false
  try {
    const res = await getProjectLifecycle(projectId.value || undefined)
    items.value = res.items
    total.value = res.total
    if (!projectId.value && !allProjects.value.length) {
      allProjects.value = res.items.map((r) => ({
        projectId: r.projectId,
        projectNo: r.projectNo,
        projectName: r.projectName,
      }))
    }
  } catch {
    failed.value = true
  } finally {
    loading.value = false
  }
}

function onProjectChange(value: number | string) {
  projectId.value = Number(value) || undefined
  load()
}

function fmt(value: number | undefined | null): string {
  return (Number(value) || 0).toFixed(2)
}

onMounted(load)
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <PageHeader :title="t('modelcenter.lifecycle.title')">
      <template #actions>
        <el-button :loading="loading" @click="load">{{ t('modelcenter.common.refresh') }}</el-button>
      </template>
    </PageHeader>

    <el-alert v-if="failed" type="error" :closable="false" :title="t('modelcenter.common.loadFailed')" />

    <el-card shadow="never" class="lc-card">
      <div class="lc-toolbar">
        <span class="lc-filter-label">{{ t('modelcenter.lifecycle.filterProject') }}</span>
        <el-select :model-value="projectId ?? 0" style="width: 300px" @update:model-value="onProjectChange">
          <el-option v-for="opt in projectOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
        <span class="lc-total">{{ t('modelcenter.common.count') }}: {{ total }}</span>
      </div>

      <ListTable :columns="columns" :data="items" :loading="loading" :show-pagination="false" height="560">
        <template #status="{ row }">
          <el-tag size="small" effect="light" round>{{ row.statusText || row.status }}</el-tag>
        </template>

        <template #progress="{ row }">
          <el-progress :percentage="Math.round(Number(row.progress) || 0)" :stroke-width="8" />
        </template>

        <template #wbs="{ row }">
          <span>{{ row.wbs.done }} / {{ row.wbs.total }}</span>
          <span class="lc-muted">({{ row.wbs.rate }}%)</span>
        </template>

        <template #review="{ row }">
          <span>{{ t('modelcenter.lifecycle.reviewRounds') }}: {{ row.review.rounds }}</span>
          <span class="lc-muted">
            / {{ t('modelcenter.lifecycle.reviewOpenRounds') }}: {{ row.review.openRounds }} /
            {{ t('modelcenter.lifecycle.reviewOpenItems') }}: {{ row.review.openItems }}
          </span>
        </template>

        <template #cost="{ row }">{{ fmt(row.cost?.total) }}</template>

        <template #shipment="{ row }">
          <span>{{ t('modelcenter.lifecycle.shipmentSigned') }}: {{ row.shipment.signed }} / {{ row.shipment.total }}</span>
        </template>

        <template #closure="{ row }">
          <el-tag v-if="row.closure.status" size="small" effect="light" round>
            {{ row.closure.statusText || row.closure.status }}
          </el-tag>
          <span v-else>-</span>
          <span v-if="row.closure.archivedAt" class="lc-muted">{{ row.closure.archivedAt }}</span>
        </template>

        <template #gates="{ row }">
          <el-tag :type="row.gatesPassed ? 'success' : 'warning'" size="small" effect="light" round>
            {{ row.gatesPassed ? t('modelcenter.lifecycle.gatesPassed') : t('modelcenter.lifecycle.gatesBlocked') }}
          </el-tag>
          <span class="lc-gates">
            <el-tooltip v-for="gate in row.gates" :key="gate.code" :content="gate.detail" placement="top">
              <el-tag :type="gate.passed ? 'success' : 'danger'" size="small" effect="plain" round>
                {{ gate.label }}
              </el-tag>
            </el-tooltip>
          </span>
        </template>
      </ListTable>
    </el-card>
  </div>
</template>

<style scoped>
.lc-card {
  flex-shrink: 0;
}

.lc-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
}

.lc-filter-label {
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}

.lc-total {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.lc-muted {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.lc-gates {
  display: inline-flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1);
  margin-left: var(--bs-space-2);
}
</style>
