<script setup lang="ts">
/** 安全巡检 · 巡检计划页签内容区（列表 / 检索 / 状态页签 / 行操作）。 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import type { SortChange } from '@/components/list/types'
import { deleteSafetyPlan, type SafetyPlan } from '@/api/safety'
import { planStatusLabel, planStatusTag } from '../composables/useSafetyStatusMaps'

defineOptions({ name: 'PlanTab' })

const props = defineProps<{
  search: Record<string, unknown>
  tabs: StatusTabItem[]
  items: SafetyPlan[]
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
  (e: 'edit', row: SafetyPlan): void
  (e: 'action', key: string, row: Record<string, unknown>): void
}>()

const { t } = useI18n()

const planTypeOptions = computed(() => [
  { label: t('safety.plan.typeDaily'), value: 'daily' },
  { label: t('safety.plan.typeWeekly'), value: 'weekly' },
  { label: t('safety.plan.typeMonthly'), value: 'monthly' },
  { label: t('safety.plan.typeSpecial'), value: 'special' },
])

const planFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'safety.plan.keyword',
    placeholderKey: 'safety.plan.searchPlaceholder',
    width: 260,
  },
  {
    key: 'plan_type',
    labelKey: 'safety.plan.type',
    type: 'select',
    options: planTypeOptions.value,
    width: 160,
  },
])

// 列宽合计控制在 ~1010px：常见桌面内容区（1265px 视口 ≈ 1033px）内不出现横向滚动，
// 右固定操作列才不会盖住「周期（天）」等中间列（FB202612150011）。
const planColumns: ListColumn[] = [
  { prop: 'planNo', labelKey: 'safety.plan.no', width: 150, fixed: 'left' },
  { prop: 'name', labelKey: 'safety.plan.name', minWidth: 150 },
  { prop: 'planTypeText', labelKey: 'safety.plan.type', width: 90 },
  { prop: 'targetArea', labelKey: 'safety.plan.area', minWidth: 120 },
  { prop: 'cycleDays', labelKey: 'safety.plan.cycle', width: 100 },
  { prop: 'nextDate', labelKey: 'safety.plan.nextDate', width: 110 },
  { prop: 'ownerName', labelKey: 'safety.plan.owner', width: 90 },
  // FB202612150011 #11②：末列改弹性（minWidth），配合右侧固定操作列不再挤压/遮挡表头
  { prop: 'status', labelKey: 'safety.plan.status', minWidth: 90 },
]

function planActions(row: SafetyPlan): ActionItem[] {
  return [
    { key: 'edit', tip: 'common.action.edit', perm: 'safety:inspection:edit' },
    {
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'safety:inspection:delete',
      dangerRequest: () => ({
        title: row.planNo,
        remove: () => deleteSafetyPlan(row.id),
        onDone: () => emit('search'),
      }),
    },
  ]
}
</script>

<template>
  <div class="pane">
    <SearchBar
      :model-value="props.search"
      :fields="planFields"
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
        :columns="planColumns"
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
        <template #planNo="{ row }">
          <el-button link type="primary" @click="emit('edit', row)">
            {{ row.planNo }}
          </el-button>
        </template>
        <template #status="{ row }">
          <el-tag :type="planStatusTag(row.status)" size="small" effect="light" round>
            {{ planStatusLabel(row.status, t) }}
          </el-tag>
        </template>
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
                :actions="planActions(row)"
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
