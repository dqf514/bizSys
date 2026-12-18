<script setup lang="ts">
/**
 * 数据与样件销毁单（`ehs_destroy_record`）—— **不可逆动作，口径最严**。
 *
 * - 提交 / 批准 / 驳回三条边是 **engine-bound**：人工流转端点一律 `67007`，
 *   `transitions` 也不输出它们，所以页脚是独立的「提交审批」按钮（走 `POST …/submit`）；
 * - 批准**只是许可**：实际销毁走人工边「执行销毁」，守卫要求**库里已登记见证人**
 *   —— 所以「已批准」态仍可编辑（补见证人）；
 * - 审批中锁定不可改 / 删；已销毁锁定。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { destroyRecordApi, submitDestroyRecord } from '@/api/ehs'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'DestroyRecordList' })

const NS = 'ehs.destroy'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'destroyNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'objectType', width: 130, formatter: fmt('objectType') },
  { prop: 'objectRef', minWidth: 160, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'method', width: 130, formatter: fmt('method') },
  { prop: 'qty', width: 100 },
  { prop: 'witness', minWidth: 120, showOverflowTooltip: true },
  { prop: 'executor', minWidth: 120, showOverflowTooltip: true },
  { prop: 'destroyDate', width: 120 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  {
    key: 'object_type',
    labelKey: `${NS}.field.object_type`,
    type: 'select',
    options: opts('object_type'),
    width: 150,
  },
  { key: 'object_ref', labelKey: `${NS}.field.object_ref`, width: 170 },
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 160 },
  { key: 'method', labelKey: `${NS}.field.method`, type: 'select', options: opts('method'), width: 140 },
  { key: 'witness', labelKey: `${NS}.field.witness`, width: 140 },
  { key: 'executor', labelKey: `${NS}.field.executor`, width: 140 },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="destroyRecordApi"
    perm-prefix="ehs:destroy"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['approving', 'destroyed']"
    doc-no-prop="destroyNo"
    :system-fields="['destroy_no']"
    :approval="{ bizType: 'mc_destroy_record', submitPerm: 'ehs:destroy:submit' }"
    :submit-fn="submitDestroyRecord"
  />
</template>
