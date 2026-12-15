<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import type { PartnerContact } from '@/api/types'

defineOptions({ name: 'CustomerContactTable' })

const props = defineProps<{
  rows: PartnerContact[]
  actions: (row: PartnerContact) => ActionItem[]
}>()

const emit = defineEmits<{
  (e: 'row-action', key: string, row: PartnerContact): void
}>()

const { t } = useI18n()

/**
 * 原表只有 `remark` 列带 `show-overflow-tooltip`（ResponsiveTable 默认开启，保留默认），
 * 其余列显式关掉以保持原状。
 * 操作列原为 `align="center" header-align="center"` —— Element Plus 的
 * `realHeaderAlign = headerAlign || align`，只给 `align` 表头同样居中。
 */
const columns: ListColumn[] = [
  { prop: 'name', labelKey: 'crm.contact.name', minWidth: 100, showOverflowTooltip: false },
  { prop: 'position', labelKey: 'crm.contact.position', width: 110, showOverflowTooltip: false },
  { prop: 'phone', labelKey: 'crm.contact.phone', width: 130, showOverflowTooltip: false },
  { prop: 'email', labelKey: 'crm.contact.email', minWidth: 140, showOverflowTooltip: false },
  { prop: 'remark', labelKey: 'crm.contact.remark', minWidth: 100 },
  { prop: '__operate', labelKey: 'common.action.operate', width: 90, fixed: 'right', align: 'center', showOverflowTooltip: false },
]

/** 未走专用模板的列按 prop 取原值 —— 与原裸 el-table 默认单元格一致（不补 '-'） */
function rawCell(row: PartnerContact, prop: string): unknown {
  return Reflect.get(row, prop)
}
</script>

<template>
  <ResponsiveTable :columns="columns" :data="props.rows" :show-pagination="false">
    <template #cell="{ row, col }">
      <template v-if="col.prop === 'name'">
        {{ row.name }}
        <el-tag v-if="row.isPrimary" size="small" type="warning" effect="plain" class="primary-tag">
          {{ t('crm.contact.primaryTag') }}
        </el-tag>
      </template>
      <ActionBar
        v-else-if="col.prop === '__operate'"
        :actions="props.actions(row as PartnerContact)"
        @select="(key: string) => emit('row-action', key, row)"
      />
      <span v-else>{{ rawCell(row, col.prop) }}</span>
    </template>
  </ResponsiveTable>
</template>

<style scoped>
.primary-tag {
  margin-left: var(--bs-space-1);
}
</style>
