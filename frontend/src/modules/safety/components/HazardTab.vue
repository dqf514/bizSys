<script setup lang="ts">
/** 安全巡检 · 隐患整改页签内容区（列表 / 检索 / 状态页签 / 行操作）。 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import type { SortChange } from '@/components/list/types'
import type { SafetyHazard } from '@/api/safety'
import {
  hazardStatusLabel,
  hazardStatusTag,
  levelLabel,
  levelTag,
} from '../composables/useSafetyStatusMaps'

defineOptions({ name: 'HazardTab' })

const props = defineProps<{
  search: Record<string, unknown>
  tabs: StatusTabItem[]
  items: SafetyHazard[]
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
  (e: 'action', key: string, row: Record<string, unknown>): void
}>()

const { t } = useI18n()

const levelOptions = computed(() => [
  { label: t('safety.hazard.levelLow'), value: 'low' },
  { label: t('safety.hazard.levelMedium'), value: 'medium' },
  { label: t('safety.hazard.levelHigh'), value: 'high' },
  { label: t('safety.hazard.levelCritical'), value: 'critical' },
])

const hazardFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'safety.hazard.keyword',
    placeholderKey: 'safety.hazard.searchPlaceholder',
    width: 260,
  },
  {
    key: 'level',
    labelKey: 'safety.hazard.level',
    type: 'select',
    options: levelOptions.value,
    width: 150,
  },
])

const hazardColumns: ListColumn[] = [
  { prop: 'hazardNo', labelKey: 'safety.hazard.no', width: 165, fixed: 'left' },
  { prop: 'description', labelKey: 'safety.hazard.description', minWidth: 220 },
  { prop: 'level', labelKey: 'safety.hazard.level', width: 100 },
  { prop: 'responsibleName', labelKey: 'safety.hazard.responsible', width: 110 },
  { prop: 'deadline', labelKey: 'safety.hazard.deadline', width: 140 },
  { prop: 'status', labelKey: 'safety.hazard.status', width: 110 },
]

function hazardActions(row: SafetyHazard): ActionItem[] {
  const acts: ActionItem[] = []
  if (row.status === 'open' || row.status === 'rectifying') {
    acts.push({
      key: 'rectify',
      tip: 'safety.hazard.rectifyAction',
      perm: 'safety:hazard:rectify',
    })
  }
  if (row.status === 'verified') {
    acts.push({
      key: 'verify',
      tip: 'safety.hazard.verifyAction',
      perm: 'safety:hazard:verify',
    })
  }
  return acts
}
</script>

<template>
  <div class="pane">
    <SearchBar
      :model-value="props.search"
      :fields="hazardFields"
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
        :columns="hazardColumns"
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
        <template #level="{ row }">
          <el-tag :type="levelTag(row.level)" size="small" effect="light" round>
            {{ levelLabel(row.level, t) }}
          </el-tag>
        </template>
        <template #deadline="{ row }">
          <span>
            {{ row.deadline || '-' }}
            <el-tag v-if="row.overdue" type="danger" size="small" effect="light" round>
              {{ t('safety.hazard.overdue') }}
            </el-tag>
          </span>
        </template>
        <template #status="{ row }">
          <el-tag :type="hazardStatusTag(row.status)" size="small" effect="light" round>
            {{ hazardStatusLabel(row.status, t) }}
          </el-tag>
        </template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="120"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar
                :actions="hazardActions(row)"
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
