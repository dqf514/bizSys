<script setup lang="ts">
/**
 * 内部审核（`qms_internal_audit`）。
 *
 * 单号由后端取号（`IA`），不允许改；审核关闭前必须先完成整改验证（`verified`）。
 */
import { computed } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { internalAuditApi } from '@/api/quality'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'InternalAuditList' })

const NS = 'quality.audit'
const { opts, fmt } = useLedgerOptions(NS)

const columns: ListColumn[] = [
  { prop: 'auditNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'auditType', width: 120, formatter: fmt('auditType') },
  { prop: 'scope', minWidth: 200, showOverflowTooltip: true },
  { prop: 'auditDate', width: 120 },
  { prop: 'auditor', width: 120, showOverflowTooltip: true },
  { prop: 'auditee', width: 140, showOverflowTooltip: true },
  { prop: 'findingsCount', width: 110, align: 'right' },
  { prop: 'ncCount', width: 120, align: 'right' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'auditor', labelKey: `${NS}.field.auditor`, width: 150 },
  { key: 'auditee', labelKey: `${NS}.field.auditee`, width: 150 },
  {
    key: 'audit_type',
    labelKey: `${NS}.field.audit_type`,
    type: 'select',
    options: opts('audit_type'),
    width: 150,
  },
])
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="internalAuditApi"
    perm-prefix="quality:audit"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['closed']"
    doc-no-prop="auditNo"
    :system-fields="['audit_no']"
  />
</template>
