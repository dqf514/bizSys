<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import type { PartnerAccount } from '@/api/types'

defineOptions({ name: 'CustomerAccountTable' })

const props = defineProps<{
  rows: PartnerAccount[]
  actionsOf: (row: PartnerAccount) => ActionItem[]
  portalRegisterUrl: string
}>()

const emit = defineEmits<{
  (e: 'row-action', key: string, row: PartnerAccount): void
  (e: 'copy-url'): void
}>()

const { t } = useI18n()

/**
 * 原表只有 `email` 列带 `show-overflow-tooltip`（ResponsiveTable 默认开启，保留默认），
 * 其余列显式关掉以保持原状。
 */
const columns: ListColumn[] = [
  { prop: 'username', labelKey: 'crm.account.username', width: 130, showOverflowTooltip: false },
  { prop: 'contactName', labelKey: 'crm.account.contactName', width: 100, showOverflowTooltip: false },
  { prop: 'phone', labelKey: 'crm.account.phone', width: 130, showOverflowTooltip: false },
  { prop: 'email', labelKey: 'crm.account.email', minWidth: 140 },
  { prop: 'status', labelKey: 'crm.account.status', width: 90, showOverflowTooltip: false },
  { prop: 'createTime', labelKey: 'crm.account.createTime', width: 150, showOverflowTooltip: false },
  { prop: 'reviewInfo', labelKey: 'crm.account.reviewInfo', minWidth: 150, showOverflowTooltip: false },
  { prop: '__operate', labelKey: 'common.action.operate', width: 90, fixed: 'right', align: 'center', showOverflowTooltip: false },
]

/** 未走专用模板的列按 prop 取原值 —— 与原裸 el-table 默认单元格一致（不补 '-'） */
function rawCell(row: PartnerAccount, prop: string): unknown {
  return Reflect.get(row, prop)
}
</script>

<template>
  <!--
    原裸 `el-table` 用 `<template #empty>` 定制了空态（门户注册地址 + 复制按钮）。
    ResponsiveTable 不透出 `empty` 插槽，所以外层 v-if / v-else：空数据时渲染原空态块
    （HTML 结构与 class 完全照抄），非空时渲染 ResponsiveTable —— 桌面与移动空态都保持原样。
  -->
  <div v-if="!props.rows.length" class="account-empty">
    <p>{{ t('crm.account.emptyTip') }}</p>
    <p class="portal-url-row">
      <span>{{ t('crm.account.portalRegisterTip') }}{{ t('common.format.colon') }}{{ props.portalRegisterUrl }}</span>
      <el-button size="small" text type="primary" @click="emit('copy-url')">
        {{ t('common.action.copy') }}
      </el-button>
    </p>
  </div>
  <ResponsiveTable v-else :columns="columns" :data="props.rows" :show-pagination="false">
    <template #cell="{ row, col }">
      <StatusTag v-if="col.prop === 'status'" :status="String(row.status)" i18n-prefix="common.status" />
      <span v-else-if="col.prop === 'reviewInfo'">
        {{ [row.reviewName, row.reviewAt].filter(Boolean).join(' · ') || '-' }}
      </span>
      <ActionBar
        v-else-if="col.prop === '__operate'"
        :actions="props.actionsOf(row)"
        @select="(key: string) => emit('row-action', key, row)"
      />
      <span v-else>{{ rawCell(row, col.prop) }}</span>
    </template>
  </ResponsiveTable>
</template>

<style scoped>
.account-empty {
  padding: var(--bs-space-4) var(--bs-space-3);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
  text-align: center;
}

.account-empty p {
  margin: 0 0 var(--bs-space-2);
}

.portal-url-row {
  display: inline-flex;
  align-items: center;
  gap: var(--bs-space-1);
  word-break: break-all;
}
</style>
