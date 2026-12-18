<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import PageHeader from '@/components/common/PageHeader.vue'
import ListTable from '@/components/list/ListTable.vue'
import type { ListColumn } from '@/components/list/types'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import {
  getRecycleSettings,
  listRecycleBin,
  purgeRecycleEntry,
  recycleModules,
  restoreRecycleEntry,
  updateRecycleSettings,
} from '@/api/admin'
import type { RecycleEntry } from '@/api/types'

defineOptions({ name: 'RecycleBinList' })

const { t, te } = useI18n()

const items = ref<RecycleEntry[]>([])
const modules = ref<{ module: string; count: number }[]>([])
const retentionDays = ref(180)
const retentionOptions = ref<number[]>([30, 90, 180])
const loading = ref(false)
const query = reactive({ keyword: '', module: '' })
/** 服务端分页：回收站保留期 180 天，条目很容易超过 200 —— 拉全量会让第 201 条起凭空消失 */
const page = ref(1)
const size = ref(20)
const total = ref(0)

const moduleOptions = computed(() =>
  modules.value.map((m) => ({ label: `${m.module} (${m.count})`, value: m.module })),
)

const searchFields = computed<SearchField[]>(() => [
  { key: 'keyword', labelKey: 'common.action.search', type: 'input', width: 240 },
  { key: 'module', labelKey: 'knowledge.common.type', type: 'select', width: 200, options: moduleOptions.value },
])

async function load() {
  loading.value = true
  try {
    const params: Record<string, unknown> = { page: page.value, size: size.value }
    if (query.keyword) params.q = query.keyword
    // 后端白名单只认 filters[module]，裸 module= 会被静默忽略
    if (query.module) params['filters[module]'] = query.module
    const data = await listRecycleBin(params as never)
    items.value = data.items ?? []
    total.value = data.total ?? items.value.length
  } catch {
    items.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

function search() {
  page.value = 1
  void load()
}

function setPage(next: number) {
  page.value = next
  void load()
}

function setSize(next: number) {
  size.value = next
  page.value = 1
  void load()
}

async function loadSettings() {
  try {
    const data = await getRecycleSettings()
    retentionDays.value = data.retentionDays
    if (data.options?.length) retentionOptions.value = data.options
  } catch {
    /* http 层已提示 */
  }
}

async function loadModules() {
  try {
    const data = await recycleModules()
    modules.value = data.items ?? []
  } catch {
    modules.value = []
  }
}

onMounted(async () => {
  await Promise.all([loadSettings(), loadModules()])
  await load()
})

function resetQuery() {
  query.keyword = ''
  query.module = ''
  search()
}

const columns = computed<ListColumn[]>(() => [
  { prop: 'title', labelKey: 'knowledge.common.name', minWidth: 200 },
  { prop: 'resource', labelKey: 'knowledge.common.type', width: 150, slot: 'resource' },
  // FB202612170001 §四.10：module 列此前与 resource 列同用「类型」键 → 表头重复两列
  { prop: 'module', labelKey: 'admin.recycle.module', width: 130 },
  { prop: 'deletedByName', labelKey: 'knowledge.common.operator', width: 130 },
  { prop: 'deletedAt', labelKey: 'knowledge.common.updateTime', minWidth: 160 },
  { prop: 'purgeAfter', labelKey: 'knowledge.common.expireAt', minWidth: 160 },
  { prop: 'actions', labelKey: 'common.action.operate', width: 120, fixed: 'right', align: 'center', slot: 'actions' },
])

/** 类型列翻译（FB202612170001 §四.10）：resource 是后端 track() 的 PascalCase 资源码，
 *  逐值登记在 admin.recycle.resource.*；未登记的新资源码回落原文（不显示裸键名）。 */
function resourceLabel(value: unknown): string {
  const raw = String(value ?? '')
  if (!raw) return '-'
  const key = `admin.recycle.resource.${raw}`
  return te(key) ? t(key) : raw
}

const rowActions = computed<ActionItem[]>(() => [
  { key: 'restore', tip: 'common.action.enable', perm: 'admin:recycle:restore' },
  { key: 'purge', tip: 'common.action.delete', perm: 'admin:recycle:purge' },
])

function onAction(key: string, row: RecycleEntry) {
  if (key === 'restore') void doRestore(row)
  else if (key === 'purge') void doPurge(row)
}

async function doRestore(row: RecycleEntry) {
  await restoreRecycleEntry(row.id)
  ElMessage.success(t('common.message.saveSuccess'))
  await Promise.all([load(), loadModules()])
}

async function doPurge(row: RecycleEntry) {
  try {
    await ElMessageBox.confirm(t('common.message.deleteConfirm'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  await purgeRecycleEntry(row.id)
  ElMessage.success(t('common.message.deleteSuccess'))
  await Promise.all([load(), loadModules()])
}

const savingSetting = ref(false)

async function saveRetention() {
  savingSetting.value = true
  try {
    const res = await updateRecycleSettings(retentionDays.value)
    retentionDays.value = res.retentionDays
    ElMessage.success(t('common.message.saveSuccess'))
    await load()
  } catch {
    /* http 层已提示 */
  } finally {
    savingSetting.value = false
  }
}
</script>

<template>
  <div class="bs-page">
    <PageHeader :title="t('menu.recycle')">
      <template #actions>
        <el-button @click="load()">{{ t('common.action.refresh') }}</el-button>
      </template>
    </PageHeader>

    <div class="bs-page-card">
      <div class="recycle-setting">
        <span class="recycle-setting-label">{{ t('admin.recycle.retentionDays') }}</span>
        <el-select v-model="retentionDays" size="small" style="width: 120px">
          <el-option v-for="d in retentionOptions" :key="d" :label="`${d} ${t('admin.recycle.days')}`" :value="d" />
        </el-select>
        <span class="recycle-setting-tip">{{ t('admin.recycle.retentionTip') }}</span>
        <el-button
          v-permission="'admin:recycle:setting'"
          type="primary"
          size="small"
          :loading="savingSetting"
          @click="saveRetention()"
        >
          {{ t('common.action.save') }}
        </el-button>
      </div>

      <SearchBar v-model="query" :fields="searchFields" @search="search()" @reset="resetQuery" />

      <ListTable
        :columns="columns"
        :data="items"
        :loading="loading"
        :total="total"
        :page="page"
        :size="size"
        row-key="id"
        @update:page="setPage"
        @update:size="setSize"
      >
        <template #resource="{ row }">
          {{ resourceLabel(row.resource) }}
        </template>
        <template #actions="{ row }">
          <ActionBar
            :actions="rowActions"
            @select="(key: string) => onAction(key, row)"
          />
        </template>
      </ListTable>
    </div>
  </div>
</template>

<style scoped>
.recycle-setting {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-2);
  flex-wrap: wrap;
}

.recycle-setting-label {
  font-weight: 600;
}

.recycle-setting-tip {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
