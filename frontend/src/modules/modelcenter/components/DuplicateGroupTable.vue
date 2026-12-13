<script setup lang="ts">
/**
 * 同键多行分组诊断（模型中心 0.39.0）—— **只读，不合并、不删除**。
 *
 * 只把「同一业务键出现多行」摆出来给管理员看（例如同一来源单号被归集了两条成本行、
 * 同一项目出现两个同版本号的报价）。合并 / 去重涉及金额与单据归属，必须由业务侧
 * 显式处置，本页**没有任何写操作**。
 *
 * `groups` 本身即分组结果（没有单独的 checks 清单），所以筛选下拉的选项从
 * 当前返回的分组里按 `code` 去重派生；`code` 只用于服务端过滤。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import type { McDuplicateGroup, McDuplicates } from '@/api/types'

const props = withDefaults(
  defineProps<{
    data: McDuplicates | null
    loading?: boolean
    /** 当前只看哪一条检查（空 = 全部） */
    code?: string
  }>(),
  {
    loading: false,
    code: '',
  },
)

const emit = defineEmits<{
  (e: 'select', code: string): void
}>()

const { t } = useI18n()

const columns: ListColumn[] = [
  { prop: 'label', labelKey: 'modelcenter.qc.duplicates.check', minWidth: 180 },
  { prop: 'table', labelKey: 'modelcenter.qc.duplicates.table', width: 170 },
  { prop: 'columns', labelKey: 'modelcenter.qc.duplicates.columns', width: 190, slot: 'columns' },
  { prop: 'key', labelKey: 'modelcenter.qc.duplicates.key', minWidth: 220, slot: 'key' },
  { prop: 'count', labelKey: 'modelcenter.qc.duplicates.count', width: 90, align: 'right' },
  { prop: 'ids', labelKey: 'modelcenter.qc.duplicates.ids', minWidth: 180, slot: 'ids' },
]

const groups = computed<McDuplicateGroup[]>(() => props.data?.groups ?? [])

const checkOptions = computed(() => {
  const seen = new Map<string, string>()
  for (const g of groups.value) {
    if (!seen.has(g.code)) seen.set(g.code, g.label)
  }
  return [
    { label: t('common.action.all'), value: '' },
    ...[...seen.entries()].map(([value, label]) => ({ label, value })),
  ]
})

function joinColumns(row: McDuplicateGroup): string {
  return (row.columns ?? []).join(' / ')
}

function joinKey(row: McDuplicateGroup): string {
  return Object.entries(row.key ?? {})
    .map(([k, v]) => `${k}=${v}`)
    .join(' / ')
}

function joinIds(row: McDuplicateGroup): string {
  return (row.ids ?? []).join(', ')
}
</script>

<template>
  <div class="dup-table">
    <el-alert type="info" :closable="false" :title="t('modelcenter.qc.duplicates.readOnlyTip')" />

    <div class="dup-toolbar">
      <span class="dup-toolbar-label">{{ t('modelcenter.qc.orphans.filterCheck') }}</span>
      <el-select
        :model-value="props.code"
        style="width: 280px"
        @update:model-value="emit('select', String($event ?? ''))"
      >
        <el-option v-for="opt in checkOptions" :key="opt.value || 'all'" :label="opt.label" :value="opt.value" />
      </el-select>
      <span class="dup-total">{{ t('modelcenter.qc.duplicates.total') }}: {{ props.data?.total ?? 0 }}</span>
    </div>

    <ListTable
      :columns="columns"
      :data="groups"
      :loading="props.loading"
      :show-pagination="false"
      height="420"
    >
      <template #columns="{ row }">{{ joinColumns(row) }}</template>
      <template #key="{ row }">{{ joinKey(row) }}</template>
      <template #ids="{ row }">{{ joinIds(row) }}</template>
    </ListTable>
  </div>
</template>

<style scoped>
.dup-table {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.dup-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--bs-space-2);
}

.dup-toolbar-label {
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}

.dup-total {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}
</style>
