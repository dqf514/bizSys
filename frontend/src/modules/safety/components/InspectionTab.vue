<script setup lang="ts">
/** 安全巡检 · 巡检记录页签内容区（列表 / 检索 / 状态页签 / 行操作）。 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import type { SortChange } from '@/components/list/types'
import { deleteSafetyInspection, type SafetyInspection } from '@/api/safety'
import {
  inspectionStatusLabel,
  inspectionStatusTag,
  resultLabel,
  resultTag,
} from '../composables/useSafetyStatusMaps'

defineOptions({ name: 'InspectionTab' })

const props = defineProps<{
  search: Record<string, unknown>
  tabs: StatusTabItem[]
  items: SafetyInspection[]
  loading: boolean
  total: number
  page: number
  size: number
  status: string
}>()

const emit = defineEmits<{
  (e: 'update:search', v: Record<string, unknown>): void
  (e: 'search'): void
  (e: 'reset'): void
  (e: 'update:status', v: string): void
  (e: 'update:page', v: number): void
  (e: 'update:size', v: number): void
  (e: 'sort-change', payload: SortChange): void
  (e: 'edit', row: SafetyInspection): void
  (e: 'action', key: string, row: Record<string, unknown>): void
}>()

const { t } = useI18n()

const resultOptions = computed(() => [
  { label: t('safety.inspection.resultNormal'), value: 'normal' },
  { label: t('safety.inspection.resultAbnormal'), value: 'abnormal' },
])

const inspectionFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'safety.inspection.keyword',
    placeholderKey: 'safety.inspection.searchPlaceholder',
    width: 260,
  },
  {
    key: 'result',
    labelKey: 'safety.inspection.result',
    type: 'select',
    options: resultOptions.value,
    width: 150,
  },
])

const inspectionColumns: ListColumn[] = [
  { prop: 'recordNo', labelKey: 'safety.inspection.no', width: 165, fixed: 'left' },
  { prop: 'planName', labelKey: 'safety.inspection.plan', minWidth: 160 },
  { prop: 'area', labelKey: 'safety.inspection.area', minWidth: 130 },
  { prop: 'inspectDate', labelKey: 'safety.inspection.date', width: 120 },
  { prop: 'inspectorName', labelKey: 'safety.inspection.inspector', width: 110 },
  { prop: 'result', labelKey: 'safety.inspection.result', width: 100 },
  { prop: 'abnormalCount', labelKey: 'safety.inspection.abnormalCount', width: 110 },
  { prop: 'status', labelKey: 'safety.inspection.status', width: 100 },
]

function inspectionActions(row: SafetyInspection): ActionItem[] {
  const acts: ActionItem[] = []
  if (row.status === 'draft') {
    acts.push({ key: 'edit', tip: 'common.action.edit', perm: 'safety:inspection:edit' })
    acts.push({
      key: 'submit',
      tip: 'safety.inspection.submitAction',
      perm: 'safety:inspection:submit',
    })
    acts.push({
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'safety:inspection:delete',
      dangerRequest: () => ({
        title: row.recordNo,
        remove: () => deleteSafetyInspection(row.id),
        onDone: () => emit('search'),
      }),
    })
  }
  if (row.status === 'submitted') {
    acts.push({
      key: 'close',
      tip: 'safety.inspection.closeAction',
      perm: 'safety:inspection:submit',
    })
  }
  return acts
}
</script>

<template>
  <div class="pane">
    <SearchBar
      :model-value="props.search"
      :fields="inspectionFields"
      @update:model-value="emit('update:search', $event)"
      @search="emit('search')"
      @reset="emit('reset')"
    />
    <StatusTabs
      :tabs="props.tabs"
      :model-value="props.status"
      @update:model-value="emit('update:status', $event)"
    />
    <div class="pane-table">
      <ListTable
        :columns="inspectionColumns"
        :data="props.items"
        :loading="props.loading"
        :total="props.total"
        :page="props.page"
        :size="props.size"
        row-key="id"
        @update:page="emit('update:page', $event)"
        @update:size="emit('update:size', $event)"
        @sort-change="emit('sort-change', $event)"
      >
        <template #recordNo="{ row }">
          <el-button link type="primary" @click="emit('edit', row)">
            {{ row.recordNo }}
          </el-button>
        </template>
        <template #result="{ row }">
          <el-tag :type="resultTag(row.result)" size="small" effect="light" round>
            {{ resultLabel(row.result, t) }}
          </el-tag>
        </template>
        <template #status="{ row }">
          <el-tag :type="inspectionStatusTag(row.status)" size="small" effect="light" round>
            {{ inspectionStatusLabel(row.status, t) }}
          </el-tag>
        </template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="140"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar
                :actions="inspectionActions(row)"
                @select="(k) => emit('action', k, row as unknown as Record<string, unknown>)"
              />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </div>
  </div>
</template>

<style scoped>
.pane {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  height: 100%;
  min-height: 0;
}

.pane-table {
  flex: 1 1 auto;
  min-height: 0;
}
</style>
