<script setup lang="ts">
import {onMounted, ref, computed} from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import { useFlowCapability } from '@/composables/useFlowCapability'
import { useDictOptions } from '@/composables/useDict'
import {
  listContracts,
  contractCounts,
  submitContract,
  voidContract,
  exportContracts,
} from '@/api/contract'
import type { Contract } from '@/api/types'

defineOptions({ name: 'ContractList' })

const { t } = useI18n()
/** F5：合同审批流程总开关（关闭时隐藏行内「提交审批」，否则点下去撞 70006） */
const { flowEnabled } = useFlowCapability()
const router = useRouter()
const typeOpts = useDictOptions('contract_type')

const centerOpts = useDictOptions('biz_center')
const searchModel = ref<Record<string, any>>({ q: '', lead_center: '' })
const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'contract.contract.searchName', placeholderKey: 'contract.contract.placeholderName', width: 220 },
  {
    key: 'lead_center',
    labelKey: 'contract.contract.leadCenter',
    type: 'select',
    options: centerOpts.opts.value,
    width: 170,
  },
])

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'draft', labelKey: 'contract.contract.statusDraft', count: 0 },
  { value: 'approving', labelKey: 'contract.contract.statusApproving', count: 0 },
  { value: 'approved', labelKey: 'contract.contract.statusApproved', count: 0 },
  { value: 'rejected', labelKey: 'contract.contract.statusRejected', count: 0 },
  { value: 'voided', labelKey: 'contract.contract.statusVoided', count: 0 },
])

const counts = ref<Record<string, number>>({})

async function loadCounts() {
  // 「全部」以后端下发的 `all` 为准（见 useListPage::loadCounts）
  counts.value = await list.loadCounts(contractCounts, statusTabs.value)
}

onMounted(() => void loadCounts())

const list = useListPage<Contract>({
  fetch: async (params) => {
    const data = await listContracts({
      ...params,
      q: searchModel.value.q || undefined,
      filters: searchModel.value.lead_center ? { lead_center: searchModel.value.lead_center } : undefined,
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  exportFn: (params) => exportContracts({ ...params, q: searchModel.value.q || undefined }),
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

const columns: ListColumn[] = [
  { prop: 'contractNo', labelKey: 'contract.contract.contractNo', width: 150, fixed: 'left', sortable: 'contract_no' },
  { prop: 'name', labelKey: 'contract.contract.name', minWidth: 200, fixed: 'left', sortable: 'name' },
  { prop: 'customerName', labelKey: 'contract.contract.customerName', minWidth: 150, sortable: 'customer_name' },
  { prop: 'contractType', labelKey: 'contract.contract.contractType', width: 110, sortable: 'contract_type' },
  { prop: 'leadCenter', labelKey: 'contract.contract.leadCenter', width: 130 },
  { prop: 'amount', labelKey: 'contract.contract.amount', width: 120, sortable: 'amount' },
  { prop: 'startDate', labelKey: 'contract.contract.startDate', width: 110, sortable: 'start_date' },
  { prop: 'endDate', labelKey: 'contract.contract.endDate', width: 110, sortable: 'end_date' },
  { prop: 'handlerName', labelKey: 'contract.contract.handlerName', width: 100 },
  { prop: 'status', labelKey: 'contract.contract.status', width: 100, sortable: 'status' },
  { prop: 'createTime', labelKey: 'contract.contract.createTime', width: 160, sortable: 'create_time' },
]

function centerLabel(val?: string) {
  return centerOpts.opts.value.find((o) => o.value === val)?.label || val || '-'
}

/** 行内动作随状态变化；超过 3 个自动收进「更多」 */
function rowActions(row: Contract): ActionItem[] {
  const s = String(row.status)
  const acts: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  if (['draft', 'rejected'].includes(s)) acts.push({ key: 'edit', tip: 'common.action.edit', perm: 'contract:edit' })
  if (['draft', 'rejected'].includes(s) && flowEnabled('contract')) {
    acts.push({ key: 'submit', tip: 'contract.contract.submit', perm: 'contract:submit' })
  }
  if (['draft', 'rejected', 'approved'].includes(s)) {
    acts.push({ key: 'void', tip: 'contract.contract.void', icon: 'FolderDelete', danger: true, perm: 'contract:edit' })
  }
  return acts
}

function onRowAction(key: string, row: Contract) {
  if (key === 'detail') openDetail(row)
  else if (key === 'edit') openEdit(row)
  else if (key === 'submit') void doSubmit(row)
  else if (key === 'void') void doVoid(row)
}

function openCreate() {
  router.push('/contract/contracts/new')
}

function openEdit(row: Contract) {
  router.push(`/contract/contracts/${row.id}/edit`)
}

function openDetail(row: Contract) {
  router.push(`/contract/contracts/${row.id}`)
}

async function doSubmit(row: Contract) {
  try {
    await ElMessageBox.confirm(t('contract.contract.submitConfirm'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await submitContract(row.id)
    ElMessage.success(t('common.message.submitSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}


async function doVoid(row: Contract) {
  try {
    await ElMessageBox.confirm(t('contract.contract.voidConfirm'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await voidContract(row.id)
    ElMessage.success(t('common.message.submitSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}

function fmtAmount(row: Contract) {
  const n = Number(row.amount ?? 0)
  return Number.isFinite(n) ? n.toLocaleString() : String(row.amount ?? '-')
}
</script>

<template>
  <ListPage :title="t('contract.contract.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'contract:create'" type="primary" @click="openCreate">
        {{ t('contract.contract.create') }}
      </el-button>
      <ExportButton v-permission="'contract:list:export'" :export-fn="() => list.exportList()" />
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="list.search()"
        @reset="searchModel = { q: '', lead_center: '' }; list.reset()"
      />
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(list.query.status)"
        @update:model-value="list.setStatus($event)"
      />
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="list.items.value"
        :loading="list.loading.value"
        :total="list.total.value"
        :page="Number(list.query.page)"
        :size="Number(list.query.size)"
        row-key="id"
        @update:page="list.setPage"
        @update:size="list.setSize"
        @sort-change="list.onSortChange"
      >
        <template #leadCenter="{ row }">{{ centerLabel(row.leadCenter) }}</template>
        <template #amount="{ row }">{{ fmtAmount(row) }}</template>
        <template #contractType="{ row }">
          {{
            typeOpts.opts.value.find((x) => x.value === row.contractType)?.label || row.contractType || '-'
          }}
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="contract.contract.status" />
        </template>
        <template #contractNo="{ row }">
          <el-button link type="primary" @click="openDetail(row)">{{ row.contractNo }}</el-button>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="130" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>
</template>
