<script setup lang="ts">
/** 运营协调事项列表（统一事项中心前端，工作台卡片进入，不占侧栏菜单）。 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable from '@/components/list/ListTable.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import { getOpsItemCounts, listOpsItems, operateOpsItem, type OpsItem } from '@/api/opsItem'

defineOptions({ name: 'OpsItemList' })

const { t } = useI18n()
const router = useRouter()

const viewScope = ref<'mine' | 'all'>('mine')
const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'open', labelKey: 'workbench.opsItem.status.open', count: 0 },
  { value: 'processing', labelKey: 'workbench.opsItem.status.processing', count: 0 },
  { value: 'resolved', labelKey: 'workbench.opsItem.status.resolved', count: 0 },
  { value: 'closed', labelKey: 'workbench.opsItem.status.closed', count: 0 },
  { value: 'cancelled', labelKey: 'workbench.opsItem.status.cancelled', count: 0 },
])

const searchModel = ref<{ q: string }>({ q: '' })
const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'workbench.opsItem.searchPlaceholder', width: 240 },
])

const list = useListPage<OpsItem>({
  fetch: async (params) => {
    const data = await listOpsItems({
      ...params,
      q: searchModel.value.q || undefined,
      viewScope: viewScope.value,
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'open',
})

async function loadCounts() {
  await list.loadCounts(() => getOpsItemCounts(viewScope.value), statusTabs.value)
}

function refreshAll() {
  list.refresh()
  void loadCounts()
}

onMounted(loadCounts)

function onViewScopeChange(v: 'mine' | 'all') {
  viewScope.value = v
  refreshAll()
}

const columns = [
  { prop: 'title', labelKey: 'workbench.opsItem.title', minWidth: 260 },
  { prop: 'itemTypeLabel', labelKey: 'workbench.opsItem.type', width: 150 },
  { prop: 'bizNo', labelKey: 'workbench.opsItem.bizNo', width: 150 },
  { prop: 'assigneeName', labelKey: 'workbench.opsItem.assignee', width: 110 },
  { prop: 'priority', labelKey: 'workbench.opsItem.priority', width: 100 },
  { prop: 'status', labelKey: 'workbench.opsItem.statusLabel', width: 120 },
  { prop: 'createTime', labelKey: 'workbench.opsItem.createTime', width: 165 },
]

const detailVisible = ref(false)
const current = ref<OpsItem | null>(null)
const resolutionText = ref('')
const acting = ref(false)

function openDetail(row: OpsItem) {
  current.value = row
  resolutionText.value = row.resolution || ''
  detailVisible.value = true
}

async function doAction(action: string) {
  if (!current.value) return
  if ((action === 'resolve' || action === 'close') && !resolutionText.value.trim()) {
    ElMessage.warning(t('workbench.opsItem.resolutionRequired'))
    return
  }
  acting.value = true
  try {
    const updated = await operateOpsItem(current.value.id, {
      action,
      resolution: resolutionText.value,
    })
    current.value = updated
    ElMessage.success(t('common.message.saveSuccess'))
    refreshAll()
  } catch {
    /* http notifies */
  } finally {
    acting.value = false
  }
}

function goBizLink() {
  const link = current.value?.link
  if (link && link.startsWith('/')) {
    detailVisible.value = false
    void router.push(link)
  }
}
</script>

<template>
  <ListPage :title="t('workbench.opsItem.pageTitle')" :loading="list.loading.value">
    <template #actions>
      <el-radio-group
        :model-value="viewScope"
        @update:model-value="(v: string | number | boolean | undefined) => onViewScopeChange(v === 'all' ? 'all' : 'mine')"
      >
        <el-radio-button value="mine">{{ t('workbench.opsItem.scopeMine') }}</el-radio-button>
        <el-radio-button value="all">{{ t('workbench.opsItem.scopeAll') }}</el-radio-button>
      </el-radio-group>
    </template>
    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="list.search()"
        @reset="searchModel = { q: '' }; list.reset()"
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
        @row-click="openDetail"
      >
        <template #title="{ row }">
          <el-button link type="primary" @click.stop="openDetail(row)">{{ row.title }}</el-button>
        </template>
        <template #priority="{ row }">
          <el-tag v-if="row.priority === 'urgent' || row.priority === 'high'" type="danger" size="small">
            {{ t(`workbench.opsItem.priorityMap.${row.priority}`) }}
          </el-tag>
          <span v-else>{{ t(`workbench.opsItem.priorityMap.${row.priority}`) }}</span>
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="workbench.opsItem.status" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-drawer v-model="detailVisible" :title="current?.title || ''" size="var(--bs-layout-drawer-sm)">
    <div v-if="current" class="item-detail">
      <el-descriptions :column="1" border>
        <el-descriptions-item :label="t('workbench.opsItem.no')">{{ current.itemNo }}</el-descriptions-item>
        <el-descriptions-item :label="t('workbench.opsItem.type')">{{ current.itemTypeLabel }}</el-descriptions-item>
        <el-descriptions-item :label="t('workbench.opsItem.assignee')">{{ current.assigneeName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('workbench.opsItem.bizNo')">{{ current.bizNo || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('workbench.opsItem.statusLabel')">{{ current.statusLabel }}</el-descriptions-item>
      </el-descriptions>
      <p class="item-content">{{ current.content }}</p>
      <el-input
        v-model="resolutionText"
        type="textarea"
        :rows="3"
        :placeholder="t('workbench.opsItem.resolutionPlaceholder')"
      />
      <div class="drawer-actions">
        <el-button v-if="current.link" @click="goBizLink">{{ t('workbench.opsItem.goBiz') }}</el-button>
        <el-button v-if="current.status === 'open'" :loading="acting" @click="doAction('claim')">
          {{ t('workbench.opsItem.action.claim') }}
        </el-button>
        <el-button
          v-if="current.status === 'open' || current.status === 'processing'"
          type="primary"
          :loading="acting"
          @click="doAction('resolve')"
        >
          {{ t('workbench.opsItem.action.resolve') }}
        </el-button>
        <el-button
          v-if="current.status !== 'closed' && current.status !== 'cancelled'"
          :loading="acting"
          @click="doAction('close')"
        >
          {{ t('workbench.opsItem.action.close') }}
        </el-button>
      </div>
    </div>
  </el-drawer>
</template>

<style scoped>
.item-detail {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}
.item-content {
  margin: 0;
  color: var(--bs-color-fg-default);
  white-space: pre-wrap;
}
.drawer-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}
</style>
