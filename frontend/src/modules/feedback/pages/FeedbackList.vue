<script setup lang="ts">
/**
 * 用户反馈 / 产品建议 BBS 列表（B13）。
 *
 * - 提交、查看、附议**仅需登录**（全员可反馈）；定级 / 答复能力由后端按权限下发。
 * - 状态页签计数走后端 `/feedbacks/counts`（`all` 覆盖全部状态，前端不自己累加）。
 * - 「未读 / 指派给我」视图只对开发者有意义，非开发者隐藏（后端对非开发者返回空集）。
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs from '@/components/list/StatusTabs.vue'
import ListTable from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import type { ListColumn } from '@/components/list/types'
import { useListPage } from '@/composables/useListPage'
import { useAuthStore } from '@/stores/auth'
import {
  deleteFeedback,
  getFeedbackCounts,
  listFeedbacks,
  toggleFeedbackVote,
  type FeedbackItem,
  type FeedbackScope,
} from '@/api/feedback'
import FeedbackFormDialog from '../components/FeedbackFormDialog.vue'
import { useFeedbackLabels } from '../composables/useFeedbackLabels'

defineOptions({ name: 'FeedbackList' })

const { t } = useI18n()
const router = useRouter()
const auth = useAuthStore()
const { categoryOptions, severityOptions, categoryLabel, severityLabel, statusLabel, categoryTagType, severityTagType, statusTagType } =
  useFeedbackLabels()

const isDev = computed(() => auth.hasPerm('feedback:triage:edit'))

const scope = ref<FeedbackScope>('all')
const scopeOptions = computed(() => {
  const base = [
    { value: 'all', label: t('feedback.list.scopeAll') },
    { value: 'mine', label: t('feedback.list.scopeMine') },
    { value: 'voted', label: t('feedback.list.scopeVoted') },
  ]
  if (isDev.value) {
    base.splice(2, 0, { value: 'assigned', label: t('feedback.list.scopeAssigned') })
    base.push({ value: 'unread', label: t('feedback.list.scopeUnread') })
  }
  return base
})

/* ---------------- 列表 ---------------- */

const {
  items,
  total,
  loading,
  query,
  statusTabs,
  search,
  reset,
  refresh,
  setStatus,
  setPage,
  setSize,
  onSortChange,
  loadCounts,
} = useListPage<FeedbackItem>({
  // `buildParams()` 已经把 `filters[k]` / `range[k]` 拍平，`toQuery` 原样透传
  fetch: async (params) => {
    const data = await listFeedbacks({ ...params, scope: scope.value } as Parameters<typeof listFeedbacks>[0])
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => void reloadCounts(),
})

statusTabs.value = [
  { value: 'all', labelKey: 'common.action.all' },
  { value: 'open', labelKey: 'feedback.status.open' },
  { value: 'in_progress', labelKey: 'feedback.status.in_progress' },
  { value: 'resolved', labelKey: 'feedback.status.resolved' },
  { value: 'closed', labelKey: 'feedback.status.closed' },
  { value: 'rejected', labelKey: 'feedback.status.rejected' },
  { value: 'duplicate', labelKey: 'feedback.status.duplicate' },
]

async function reloadCounts() {
  await loadCounts(() => getFeedbackCounts(scope.value), statusTabs.value)
}

const searchForm = ref<Record<string, unknown>>({ q: '', category: '', severity: '' })

const searchFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'feedback.list.keyword',
    type: 'input',
    width: 260,
    placeholderKey: 'feedback.list.keywordPlaceholder',
  },
  { key: 'category', labelKey: 'feedback.list.category', type: 'select', width: 140, options: categoryOptions.value },
  { key: 'severity', labelKey: 'feedback.list.severity', type: 'select', width: 140, options: severityOptions.value },
])

function onSearch() {
  query.q = String(searchForm.value.q ?? '')
  query.filters = {
    category: searchForm.value.category || undefined,
    severity: searchForm.value.severity || undefined,
  }
  search()
}

function onReset() {
  searchForm.value = { q: '', category: '', severity: '' }
  reset()
}

function onScopeChange(next: string | number | boolean | undefined) {
  scope.value = (next as FeedbackScope) || 'all'
  search()
}

/* ---------------- 提交 ---------------- */

const createVisible = ref(false)

function onCreated() {
  createVisible.value = false
  search()
}

/* ---------------- 行操作 ---------------- */

const columns = computed<ListColumn[]>(() => [
  { prop: 'caseNo', labelKey: 'feedback.list.caseNo', width: 150, slot: 'caseNo' },
  { prop: 'title', labelKey: 'feedback.list.title', minWidth: 260, slot: 'title' },
  { prop: 'category', labelKey: 'feedback.list.category', width: 100, slot: 'category' },
  { prop: 'severity', labelKey: 'feedback.list.severity', width: 110, slot: 'severity' },
  { prop: 'status', labelKey: 'feedback.list.status', width: 110, slot: 'status' },
  { prop: 'voteCount', labelKey: 'feedback.list.votes', width: 90, align: 'center', sortable: 'vote_count' },
  { prop: 'replyCount', labelKey: 'feedback.list.replies', width: 90, align: 'center' },
  { prop: 'reporterName', labelKey: 'feedback.list.reporter', width: 110 },
  { prop: 'createTime', labelKey: 'feedback.list.createTime', width: 170, sortable: 'create_time' },
  {
    prop: 'actions',
    labelKey: 'common.action.operate',
    width: 110,
    fixed: 'right',
    align: 'center',
    slot: 'actions',
  },
])

function rowActions(row: FeedbackItem): ActionItem[] {
  const acts: ActionItem[] = [
    { key: 'view', tip: 'common.action.detail' },
    { key: 'vote', tip: row.voted ? 'feedback.detail.voted' : 'feedback.detail.vote', icon: 'Top' },
  ]
  if (row.reporterId === auth.user?.id || auth.hasPerm('feedback:item:delete')) {
    acts.push({ key: 'delete', tip: 'common.action.delete', confirm: 'feedback.detail.deleteConfirm' })
  }
  return acts
}

function openDetail(row: FeedbackItem) {
  void router.push(`/feedback/${row.id}`)
}

async function onAction(key: string, row: FeedbackItem) {
  if (key === 'view') {
    openDetail(row)
    return
  }
  if (key === 'vote') {
    try {
      const res = await toggleFeedbackVote(row.id)
      const target = items.value.find((i) => i.id === row.id)
      if (target) {
        target.voted = res.voted
        target.voteCount = res.voteCount
      }
      void reloadCounts()
    } catch {
      /* http 层已提示 */
    }
    return
  }
  if (key === 'delete') {
    try {
      await deleteFeedback(row.id)
      ElMessage.success(t('feedback.detail.deleted'))
      search()
    } catch {
      /* http 层已提示（含 66002 已进入处理流程） */
    }
  }
}

/** 开发者视角的「未读」：未结案且本人没有已读回执 */
function isUnread(row: FeedbackItem): boolean {
  return isDev.value && !row.read && (row.status === 'open' || row.status === 'in_progress')
}
</script>

<template>
  <ListPage :title="t('feedback.title')" :loading="loading">
    <template #actions>
      <el-button type="primary" @click="createVisible = true">{{ t('feedback.create') }}</el-button>
      <el-button @click="refresh()">{{ t('common.action.refresh') }}</el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchForm" :fields="searchFields" @search="onSearch" @reset="onReset" />
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(query.status ?? 'all')"
        @update:model-value="setStatus($event)"
      />
    </template>

    <template #toolbar>
      <el-segmented :model-value="scope" :options="scopeOptions" @change="onScopeChange" />
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="items"
        :loading="loading"
        :total="total"
        :page="Number(query.page)"
        :size="Number(query.size)"
        row-key="id"
        @update:page="setPage"
        @update:size="setSize"
        @sort-change="onSortChange"
      >
        <template #caseNo="{ row }">
          <el-link type="primary" @click="openDetail(row)">{{ row.caseNo }}</el-link>
        </template>

        <template #title="{ row }">
          <div class="fb-title-cell">
            <span v-if="isUnread(row)" class="fb-unread-dot" :title="t('feedback.list.unread')" />
            <el-link type="primary" class="fb-title-link" @click="openDetail(row)">{{ row.title }}</el-link>
            <el-tag v-if="!row.isPublic" size="small" type="info">{{ t('feedback.list.private') }}</el-tag>
            <el-tag v-if="row.moduleName" size="small" type="info" effect="plain">{{ row.moduleName }}</el-tag>
          </div>
        </template>

        <template #category="{ row }">
          <el-tag size="small" :type="categoryTagType(row.category)">{{ categoryLabel(row.category) }}</el-tag>
        </template>

        <template #severity="{ row }">
          <el-tag v-if="row.severity" size="small" :type="severityTagType(row.severity)">
            {{ severityLabel(row.severity) }}
          </el-tag>
          <span v-else class="fb-muted">{{ severityLabel('') }}</span>
        </template>

        <template #status="{ row }">
          <el-tag size="small" :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag>
        </template>

        <template #actions="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(key: string) => onAction(key, row)" />
        </template>

        <template #cardFooter="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(key: string) => onAction(key, row)" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <FeedbackFormDialog v-model:visible="createVisible" @saved="onCreated" />
</template>

<style scoped>
.fb-title-cell {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  min-width: 0;
}

.fb-title-link {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.fb-unread-dot {
  flex: none;
  width: 8px;
  height: 8px;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-semantic-danger);
}

.fb-muted {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
