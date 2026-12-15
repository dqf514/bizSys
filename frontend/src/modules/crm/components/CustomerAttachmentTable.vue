<script setup lang="ts">
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import type { PartnerAttachment } from '@/api/types'

defineOptions({ name: 'CustomerAttachmentTable' })

const props = defineProps<{
  rows: PartnerAttachment[]
  actions: (row: PartnerAttachment) => ActionItem[]
  categoryLabel: (value: unknown) => string
  formatSize: (value: number) => string
}>()

const emit = defineEmits<{
  (e: 'row-action', key: string, row: PartnerAttachment): void
}>()

/**
 * 原表只有 `fileName` 列带 `show-overflow-tooltip`（ResponsiveTable 默认开启，保留默认），
 * 其余列显式关掉以保持原状。
 * `category` / `size` 原列没有 `prop`，这里补上真实字段名（单元格始终走 `#cell` 插槽）。
 */
const columns: ListColumn[] = [
  { prop: 'fileName', labelKey: 'crm.attachment.fileName', minWidth: 170 },
  { prop: 'category', labelKey: 'crm.attachment.category', width: 110, showOverflowTooltip: false },
  { prop: 'size', labelKey: 'crm.attachment.size', width: 90, align: 'right', showOverflowTooltip: false },
  { prop: 'uploaderName', labelKey: 'crm.attachment.uploader', width: 90, showOverflowTooltip: false },
  { prop: 'createTime', labelKey: 'crm.attachment.uploadTime', width: 150, showOverflowTooltip: false },
  { prop: '__operate', labelKey: 'common.action.operate', width: 90, fixed: 'right', align: 'center', showOverflowTooltip: false },
]

/** 未走专用模板的列按 prop 取原值 —— 与原裸 el-table 默认单元格一致（不补 '-'） */
function rawCell(row: PartnerAttachment, prop: string): unknown {
  return Reflect.get(row, prop)
}
</script>

<template>
  <ResponsiveTable :columns="columns" :data="props.rows" :show-pagination="false">
    <template #cell="{ row, col }">
      <span v-if="col.prop === 'category'">{{ props.categoryLabel(row.category) }}</span>
      <span v-else-if="col.prop === 'size'">{{ props.formatSize(row.size) }}</span>
      <ActionBar
        v-else-if="col.prop === '__operate'"
        :actions="props.actions(row as PartnerAttachment)"
        @select="(key: string) => emit('row-action', key, row)"
      />
      <span v-else>{{ rawCell(row, col.prop) }}</span>
    </template>
  </ResponsiveTable>
</template>
