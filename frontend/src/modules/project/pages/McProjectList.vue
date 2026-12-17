<script setup lang="ts">
/**
 * 模型中心·项目台账（0.51.0）。
 *
 * 与业务中心的「项目」是**同一份数据**（同一个 `/project/projects` 端点），
 * 这里只是按塑车云脑用户熟悉的列与入口重排：类型 / 密级 / 当前版本 / 交期 / 工序数，
 * 行操作直接进「项目工作台」。
 */
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import { useListPage } from '@/composables/useListPage'
import { listProjects, projectCounts } from '@/api/project'
import type { ListColumn } from '@/components/list/types'
import type { Project } from '@/api/types'

defineOptions({ name: 'McProjectList' })

const NS = 'project.center'
const { t } = useI18n()
const router = useRouter()

const columns: ListColumn[] = [
  // FB202612170001 §四.6：表头禁止回落英文 prop —— 全部挂 labelKey（复用现有键，不新增）
  { prop: 'projectNo', labelKey: 'project.projectNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'name', labelKey: 'project.name', minWidth: 200, showOverflowTooltip: true },
  { prop: 'projectType', labelKey: 'project.center.type', width: 120, slot: 'projectType' },
  { prop: 'customerName', labelKey: 'project.customerName', minWidth: 140, showOverflowTooltip: true },
  { prop: 'secrecyLevel', labelKey: 'project.center.secrecy', width: 90, slot: 'secrecyLevel' },
  { prop: 'currentRevision', labelKey: 'project.center.revision', width: 90 },
  { prop: 'status', labelKey: 'common.form.status', width: 100, slot: 'status' },
  { prop: 'taskCount', labelKey: 'project.taskCount', width: 90 },
  { prop: 'endDate', labelKey: 'project.endDate', width: 115 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
]

const searchFields: SearchField[] = [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 260 },
]

const searchModel = ref<Record<string, unknown>>({ q: '' })
const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', label: t('common.action.all'), count: 0 },
  { value: 'draft', label: t('project.status.draft'), count: 0 },
  { value: 'planning', label: t('project.status.planning'), count: 0 },
  { value: 'executing', label: t('project.status.executing'), count: 0 },
  { value: 'accepting', label: t('project.status.accepting'), count: 0 },
  { value: 'closed', label: t('project.status.closed'), count: 0 },
])

const list = useListPage<Project>({
  fetch: async (params) => {
    const data = await listProjects(params)
    void refreshCounts()
    return data
  },
  defaultStatus: 'all',
})
const { loading, items, query, pagination } = list

async function refreshCounts() {
  try {
    const counts = await projectCounts()
    statusTabs.value = statusTabs.value.map((tab) => ({
      ...tab,
      count: tab.value === 'all' ? counts.all : counts[tab.value] || 0,
    }))
  } catch {
    /* 统计失败不影响列表 */
  }
}

function onSearch() {
  list.query.q = String(searchModel.value.q || '')
  void list.search()
}

function onReset() {
  searchModel.value = { q: '' }
  list.query.q = ''
  void list.reset()
}

function rowActions(_row: Project): ActionItem[] {
  return [{ key: 'workspace', tip: `${NS}.action.workspace`, icon: 'View' }]
}

function onRowAction(key: string, row: Project) {
  if (key === 'workspace') void router.push(`/modelcenter/projects/${row.id}`)
}
</script>

<template>
  <ListPage :title="t(`${NS}.listTitle`)" :loading="loading">
    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="onSearch" @reset="onReset" />
    </template>

    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="String(query.status)" @update:model-value="list.setStatus" />
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="items"
        :loading="loading"
        :total="pagination.total"
        :page="pagination.page"
        :size="pagination.size"
        row-key="id"
        @update:page="list.setPage"
        @update:size="list.setSize"
      >
        <template #projectType="{ row }">
          {{ row.projectType ? t(`project.projectType.${row.projectType}`) : '-' }}
        </template>
        <template #secrecyLevel="{ row }">
          {{ row.secrecyLevel ? t(`project.secrecy.${row.secrecyLevel}`) : '-' }}
        </template>
        <template #status="{ row }">
          <el-tag size="small" :type="row.status === 'closed' ? 'success' : row.status === 'executing' ? 'warning' : 'info'">
            {{ row.statusText || t(`project.status.${row.status}`) }}
          </el-tag>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k: string) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
        <template #cardFooter="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(k: string) => onRowAction(k, row)" />
        </template>
      </ListTable>
    </template>
  </ListPage>
</template>
