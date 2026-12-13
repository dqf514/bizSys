<script setup lang="ts">
/**
 * 项目报价列表（模型中心 0.34.0）。
 *
 * 报价单据标识 = 「项目 + 版本号」（不取单号）；合计由服务端算；状态由统一状态机驱动，
 * 流转动作在详情页的 `TransitionBar` 里按后端下发的边渲染。
 */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import QuoteForm from '../components/QuoteForm.vue'
import { useListPage } from '@/composables/useListPage'
import { useRowBusy } from '@/composables/useRowBusy'
import { deleteQuote, exportQuotes, listQuotes, quoteCounts } from '@/api/project'
import type { ProjectQuote } from '@/api/types'

defineOptions({ name: 'QuoteList' })

const { t } = useI18n()
const router = useRouter()
const busy = useRowBusy()

/** `SearchBar` 的 v-model 是 `Record<string, unknown>`，关键词读出时显式转字符串 */
const searchModel = ref<Record<string, unknown>>({ q: '' })
const keyword = () => String(searchModel.value.q ?? '') || undefined
const searchFields: SearchField[] = [
  { key: 'q', labelKey: 'project.quote.searchLabel', placeholderKey: 'project.quote.searchPlaceholder', width: 240 },
]

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'draft', labelKey: 'project.quote.status.draft', count: 0 },
  { value: 'approving', labelKey: 'project.quote.status.approving', count: 0 },
  { value: 'approved', labelKey: 'project.quote.status.approved', count: 0 },
  { value: 'rejected', labelKey: 'project.quote.status.rejected', count: 0 },
  { value: 'void', labelKey: 'project.quote.status.void', count: 0 },
])

const list = useListPage<ProjectQuote>({
  fetch: async (params) => {
    const data = await listQuotes({ ...params, q: keyword() })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  exportFn: (params) => exportQuotes({ ...params, q: keyword() }),
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

async function loadCounts() {
  await list.loadCounts(quoteCounts, statusTabs.value)
}

onMounted(() => void loadCounts())

/** 「重置」要连搜索框一起清 —— `useListPage.reset()` 只清它自己的 query，关键词在本页的 searchModel 里 */
function onReset() {
  searchModel.value = { q: '' }
  list.reset()
}

const columns: ListColumn[] = [
  { prop: 'projectNo', labelKey: 'project.projectNo', width: 150 },
  { prop: 'projectName', labelKey: 'project.name', minWidth: 180 },
  { prop: 'versionNo', labelKey: 'project.quote.versionNo', width: 100, sortable: 'version_no' },
  { prop: 'totalAmount', labelKey: 'project.quote.totalAmount', width: 130, align: 'right', sortable: 'total_amount' },
  { prop: 'statusText', labelKey: 'common.form.status', width: 100, sortable: 'status' },
  { prop: 'createByName', labelKey: 'project.quote.createByName', width: 110 },
  { prop: 'approvedByName', labelKey: 'project.quote.approvedByName', width: 110 },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 160, sortable: 'create_time' },
]

function tagType(status: string): 'success' | 'warning' | 'info' | 'danger' | 'primary' {
  if (status === 'approved') return 'success'
  if (status === 'approving') return 'warning'
  if (status === 'rejected') return 'danger'
  return 'info'
}

/* ---------------- 新建 / 编辑 ---------------- */

const formVisible = ref(false)
const editing = ref<ProjectQuote | null>(null)

function openCreate() {
  editing.value = null
  formVisible.value = true
}

function openEdit(row: ProjectQuote) {
  editing.value = row
  formVisible.value = true
}

function onSaved() {
  list.refresh()
}

function openDetail(row: ProjectQuote) {
  void router.push(`/project/quotes/${row.id}`)
}

function quoteActions(row: ProjectQuote): ActionItem[] {
  const actions: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  if (row.status === 'draft' || row.status === 'rejected') {
    actions.push({ key: 'edit', tip: 'common.action.edit', perm: 'project:quote:edit' })
  }
  if (row.status === 'draft' || row.status === 'rejected' || row.status === 'void') {
    actions.push({
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'project:quote:delete',
      danger: true,
      confirm: 'common.message.deleteConfirm',
      loading: busy.isBusy(row.id),
    })
  }
  return actions
}

async function onAction(key: string, row: ProjectQuote) {
  if (key === 'detail') {
    openDetail(row)
    return
  }
  if (key === 'edit') {
    openEdit(row)
    return
  }
  if (key === 'delete') {
    try {
      await busy.run(row.id, async () => {
        await deleteQuote(row.id)
        ElMessage.success(t('common.message.deleteSuccess'))
        list.refresh()
      })
    } catch {
      /* http notifies */
    }
  }
}
</script>

<template>
  <ListPage :title="t('project.quote.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'project:quote:create'" type="primary" size="small" @click="openCreate">
        {{ t('project.quote.create') }}
      </el-button>
      <ExportButton v-permission="'project:quote:export'" :export-fn="() => list.exportList()" />
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="list.search" @reset="onReset" />
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(list.query.status)"
        @update:model-value="list.setStatus"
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
        <template #projectNo="{ row }">
          <el-button link type="primary" @click="openDetail(row)">
            {{ row.projectNo || '-' }}
          </el-button>
        </template>
        <template #statusText="{ row }">
          <el-tag size="small" effect="light" round :type="tagType(String(row.status))">
            {{ row.statusText || row.status }}
          </el-tag>
        </template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="90"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar :actions="quoteActions(row)" @select="(k) => onAction(k, row)" />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <QuoteForm v-model:visible="formVisible" :quote="editing" @saved="onSaved" />
</template>
