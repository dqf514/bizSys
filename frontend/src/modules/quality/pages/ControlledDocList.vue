<script setup lang="ts">
/**
 * 受控文件（`qms_controlled_doc`）。
 *
 * **走审批引擎且不允许人工直通**（`mc_controlled_doc` / `pass_through=False`）：
 * 提交 / 批准 / 驳回三条边是 engine-bound，人工 `POST …/transition` 会被 `67007` 拒，
 * 所以页脚是「保存草稿 + 提交审批」，提交走 `POST /quality/controlled-docs/{id}/submit`。
 *
 * 文件编号是体系编号（**手填、不发号**）；批准日期由文控员填，审批通过只补空不覆盖。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { controlledDocApi, submitControlledDoc } from '@/api/quality'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'ControlledDocList' })

const NS = 'quality.doc'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'docNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'docName', minWidth: 200, showOverflowTooltip: true },
  { prop: 'docType', width: 120, formatter: fmt('docType') },
  { prop: 'docVersion', width: 100 },
  { prop: 'secrecyLevel', width: 110, formatter: fmt('secrecyLevel') },
  { prop: 'owner', width: 120, showOverflowTooltip: true },
  { prop: 'effectiveDate', width: 120 },
  { prop: 'expireDate', width: 120 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'owner', labelKey: `${NS}.field.owner`, width: 150 },
  { key: 'doc_type', labelKey: `${NS}.field.doc_type`, type: 'select', options: opts('doc_type'), width: 150 },
  {
    key: 'secrecy_level',
    labelKey: `${NS}.field.secrecy_level`,
    type: 'select',
    options: opts('secrecy_level'),
    width: 140,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="controlledDocApi"
    perm-prefix="quality:doc"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['approving', 'approved', 'void']"
    doc-no-prop="docNo"
    :approval="{ bizType: 'mc_controlled_doc', submitPerm: 'quality:doc:submit' }"
    :submit-fn="submitControlledDoc"
  />
</template>
