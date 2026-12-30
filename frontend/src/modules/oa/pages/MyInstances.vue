<script setup lang="ts">
/** OA 我的申请：列表（状态筛选/分页）+ 详情抽屉（表单只读回显 + 流程图 + 时间线 + 撤回）。 */
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar from '@/components/list/ActionBar.vue'
import type { ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import OaInstanceDetailDrawer from '@/modules/oa/components/OaInstanceDetailDrawer.vue'
import { useListPage } from '@/composables/useListPage'
import {
  deleteOaDraft,
  exportMyOaInstances,
  listMyOaInstances,
  listOaCatalog,
  myOaInstanceCounts,
  submitOaDraft,
} from '@/api/oa'
import { useDict } from '@/composables/useDict'
import { useRowBusy } from '@/composables/useRowBusy'
import { useRouter } from 'vue-router'
import type { OaInstanceItem } from '@/api/types'

defineOptions({ name: 'MyInstances' })

const { t } = useI18n()
const { options: dictOptions } = useDict()
const router = useRouter()
const busy = useRowBusy()

const activeStatus = ref('all')
const counts = ref<Record<string, number>>({})
const statusTabs = computed<StatusTabItem[]>(() => [
  { value: 'all', labelKey: 'common.action.all', count: counts.value.all ?? 0 },
  { value: 'draft', labelKey: 'oa.status.draft', count: counts.value.draft ?? 0 },
  { value: 'running', label: t('oa.status.running'), count: counts.value.running ?? 0 },
  { value: 'approved', label: t('oa.status.approved'), count: counts.value.approved ?? 0 },
  { value: 'rejected', label: t('oa.status.rejected'), count: counts.value.rejected ?? 0 },
  { value: 'withdrawn', label: t('oa.status.withdrawn'), count: counts.value.withdrawn ?? 0 },
  { value: 'terminated', label: t('oa.status.terminated'), count: counts.value.terminated ?? 0 },
])

async function loadCounts() {
  try {
    counts.value = (await myOaInstanceCounts()) ?? {}
  } catch {
    /* counts optional */
  }
}

const searchModel = ref<Record<string, any>>({ q: '', category: '', formKey: '' })
const categoryFilterOpts = ref<{ label: string; value: string }[]>([])
const formFilterOpts = ref<{ label: string; value: string }[]>([])
const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'oa.my.searchQ', placeholderKey: 'oa.my.placeholderQ', width: 220 },
  {
    key: 'category',
    labelKey: 'oa.my.moduleFilter',
    type: 'select',
    options: categoryFilterOpts.value,
    width: 160,
  },
  {
    key: 'formKey',
    labelKey: 'oa.my.formFilter',
    type: 'select',
    options: formFilterOpts.value,
    width: 200,
  },
])

const list = useListPage<OaInstanceItem>({
  fetch: async (params) => {
    const data = await listMyOaInstances({
      ...params,
      status: activeStatus.value === 'all' ? '' : activeStatus.value,
      q: searchModel.value.q || undefined,
      filters: {
        category: searchModel.value.category || undefined,
        form_key: searchModel.value.formKey || undefined,
      },
    })
    return { items: data.items, total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

const columns: ListColumn[] = [
  { prop: 'displayNo', labelKey: 'oa.my.displayNo', width: 150, fixed: 'left', sortable: 'display_no' },
  { prop: 'formName', labelKey: 'oa.my.formName', minWidth: 130, sortable: 'form_name' },
  { prop: 'score', labelKey: 'oa.my.score', width: 95, slot: 'score' },
  { prop: 'category', labelKey: 'oa.design.category', width: 110, sortable: 'category' },
  { prop: 'status', labelKey: 'oa.my.status', width: 100, sortable: 'status' },
  { prop: 'pendingNames', labelKey: 'oa.my.pendingNames', minWidth: 120 },
  { prop: 'createTime', labelKey: 'oa.my.createTime', width: 165, sortable: 'create_time' },
  { prop: 'finishedAt', labelKey: 'oa.my.finishedAt', width: 165, sortable: 'finished_at' },
]

function switchStatus(v: string) {
  activeStatus.value = v
  list.query.page = 1
  list.refresh()
}

const categoryLabels = ref<Record<string, string>>({})
onMounted(async () => {
  void loadCounts()
  const opts = await dictOptions('oa_category')
  categoryLabels.value = Object.fromEntries(opts.map((o) => [o.value, o.label]))
  categoryFilterOpts.value = opts.map((o) => ({ label: o.label, value: String(o.value) }))
  try {
    const groups = await listOaCatalog()
    const seen = new Set<string>()
    const opts2: { label: string; value: string }[] = []
    for (const g of groups) {
      for (const f of g.forms || []) {
        if (f.key && !seen.has(f.key)) {
          seen.add(f.key)
          opts2.push({ label: f.name, value: f.key })
        }
      }
    }
    formFilterOpts.value = opts2
  } catch {
    formFilterOpts.value = []
  }
})

function categoryLabel(c: string) {
  return categoryLabels.value[c] || c || '-'
}

/* ---------- 详情抽屉 ---------- */
const drawerVisible = ref(false)
const detailId = ref<number | null>(null)

function openDetail(row: OaInstanceItem) {
  detailId.value = row.id
  drawerVisible.value = true
}

/* ---------- 草稿操作（FB202612150008 #8③：服务端草稿在「我的申请」可见/续填/提交/删除） ---------- */
function rowActions(row: OaInstanceItem): ActionItem[] {
  const acts: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  if (String(row.status) === 'draft') {
    acts.push({
      key: 'continue',
      tip: 'oa.my.continueEdit',
      icon: 'EditPen',
      loading: busy.isBusy(row.id),
    })
    acts.push({
      key: 'submitDraft',
      tip: 'oa.my.submitDraft',
      icon: 'Promotion',
      perm: 'oa:apply',
      loading: busy.isBusy(row.id),
    })
    acts.push({
      key: 'deleteDraft',
      tip: 'oa.my.deleteDraft',
      icon: 'Delete',
      danger: true,
      perm: 'oa:apply',
    })
  }
  return acts
}

function onRowAction(key: string, row: OaInstanceItem) {
  if (key === 'detail') return openDetail(row)
  if (key === 'continue') return router.push({ path: '/oa/apply', query: { draftId: String(row.id) } })
  if (key === 'submitDraft') return void doSubmitDraft(row)
  if (key === 'deleteDraft') return void doDeleteDraft(row)
}

async function doSubmitDraft(row: OaInstanceItem) {
  try {
    await ElMessageBox.confirm(t('oa.my.submitDraftTip'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  await busy.run(row.id, async () => {
    try {
      await submitOaDraft(row.id)
      ElMessage.success(t('oa.form.submitSuccess'))
      list.refresh()
    } catch {
      /* http notifies（必填缺失等校验错误由后端文案提示） */
    }
  })
}

async function doDeleteDraft(row: OaInstanceItem) {
  try {
    await ElMessageBox.confirm(t('oa.my.deleteDraftTip'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteOaDraft(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}

</script>

<template>
  <ListPage :title="t('oa.my.title')" :loading="list.loading.value">
    <template #actions>
      <ExportButton
        v-permission="'oa:my'"
        :export-fn="() => exportMyOaInstances({ status: activeStatus === 'all' ? '' : activeStatus, q: searchModel.q || undefined })"
      />
      <el-button @click="list.refresh()">{{ t('common.action.refresh') }}</el-button>
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="list.search()"
        @reset="searchModel = { q: '', category: '', formKey: '' }; list.reset()"
      />
    </template>

    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="activeStatus" @update:model-value="switchStatus" />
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
        <template #displayNo="{ row }">
          <el-button link type="primary" @click="openDetail(row as OaInstanceItem)">{{ row.displayNo }}</el-button>
        </template>
        <template #score="{ row }">
          <el-tag v-if="row.score !== null && row.score !== undefined" type="primary" size="small" effect="plain">
            {{ row.score }}
          </el-tag>
          <span v-else>-</span>
        </template>
        <template #category="{ row }">{{ categoryLabel(String(row.category)) }}</template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="oa.status" />
        </template>
        <template #pendingNames="{ row }">{{ row.pendingNames || '-' }}</template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="130" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar
                :actions="rowActions(row as OaInstanceItem)"
                @select="(k) => onRowAction(k, row as OaInstanceItem)"
              />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <OaInstanceDetailDrawer
    v-model:visible="drawerVisible"
    :instance-id="detailId"
    @changed="list.refresh()"
  />
</template>

<style scoped>


</style>
