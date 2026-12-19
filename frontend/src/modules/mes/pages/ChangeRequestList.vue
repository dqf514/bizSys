<script setup lang="ts">
/**
 * 工程变更（`mes_change_request`）。
 *
 * **走审批引擎且不允许人工直通**（`mc_change_request` / `pass_through=False`）：
 * 提交 / 批准 / 驳回三条边是 engine-bound，人工 `POST …/transition` 会被 `67007` 拒，
 * 所以页脚是「保存草稿 + 提交审批」，提交走 `POST /mes/change-requests/{id}/submit`。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { changeRequestApi, submitChangeRequest } from '@/api/mes'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'ChangeRequestList' })

const NS = 'mes.changeRequest'
const { opts } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'changeNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'changeSource', width: 110 },
  { prop: 'scope', width: 120 },
  { prop: 'riskLevel', width: 100 },
  { prop: 'ctqImpact', width: 100 },
  { prop: 'approvalPath', width: 140 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  { key: 'scope', labelKey: `${NS}.field.scope`, type: 'select', options: opts('scope'), width: 170 },
  {
    key: 'risk_level',
    labelKey: `${NS}.field.risk_level`,
    type: 'select',
    options: opts('risk_level'),
    width: 140,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="changeRequestApi"
    perm-prefix="mes:changeRequest"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['approving', 'approved', 'closed']"
    doc-no-prop="changeNo"
    related-kind="mes_change_request"
    :system-fields="['change_no']"
    :approval="{ bizType: 'mc_change_request', submitPerm: 'mes:changeRequest:submit' }"
    :submit-fn="submitChangeRequest"
  />
</template>
