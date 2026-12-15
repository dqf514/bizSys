<script setup lang="ts">
/**
 * 后台 API Key 管理（0.54.0）：发放 / 权限范围 / 调用频率 / 过期 / 轮换 / 调用历史。
 *
 * 明文 Key 只在创建 / 轮换成功时返回一次，列表与详情只显示前缀。
 */
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import DangerZone from '@/components/common/DangerZone.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import { useListPage } from '@/composables/useListPage'
import {
  apiKeyCounts,
  apiKeyPermissions,
  createApiKey,
  deleteApiKey,
  listApiKeyLogs,
  listApiKeys,
  rotateApiKey,
  updateApiKey,
  userOptions,
  type ApiKeyItem,
  type ApiKeyLogItem,
  type ApiKeyPermissionOption,
} from '@/api/admin'

defineOptions({ name: 'ApiKeyList' })

const { t } = useI18n()

const searchModel = ref<Record<string, unknown>>({ q: '' })
const searchFields: SearchField[] = [
  { key: 'q', labelKey: 'common.action.search', width: 220 },
]

const list = useListPage<ApiKeyItem>({
  fetch: async (params) => {
    const data = await listApiKeys({ ...params, q: String(searchModel.value.q ?? '') || undefined })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
})

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'enabled', labelKey: 'common.form.enabled', count: 0 },
  { value: 'disabled', labelKey: 'common.form.disabled', count: 0 },
])

async function refreshCounts() {
  await list.loadCounts(apiKeyCounts, statusTabs.value)
}

function onSearch() {
  list.query.q = String(searchModel.value.q ?? '')
  list.search()
}

function onReset() {
  searchModel.value = { q: '' }
  list.query.q = ''
  list.reset()
}

const columns: ListColumn[] = [
  { prop: 'name', labelKey: 'admin.apiKey.name', minWidth: 150, sortable: 'name' },
  { prop: 'keyPrefix', labelKey: 'admin.apiKey.keyPrefix', width: 150 },
  { prop: 'ownerName', labelKey: 'admin.apiKey.owner', width: 120 },
  { prop: 'permissions', labelKey: 'admin.apiKey.permissions', minWidth: 170, slot: 'permissions' },
  { prop: 'rateLimitPerMinute', labelKey: 'admin.apiKey.rateLimit', width: 160, slot: 'rate' },
  { prop: 'status', labelKey: 'common.form.status', width: 110 },
  { prop: 'lastUsedAt', labelKey: 'admin.apiKey.lastUsedAt', width: 160 },
  { prop: 'expiresAt', labelKey: 'admin.apiKey.expiresAt', width: 160 },
]

function rowActions(row: ApiKeyItem): ActionItem[] {
  return [
    { key: 'detail', tip: 'common.action.detail' },
    { key: 'logs', tip: 'admin.apiKey.logs', icon: 'Tickets' },
    { key: 'edit', tip: 'common.action.edit', perm: 'admin:api_key:edit' },
    { key: 'rotate', tip: 'admin.apiKey.rotate', icon: 'RefreshRight', perm: 'admin:api_key:edit' },
    {
      key: 'toggle',
      tip: row.status === 'enabled' ? 'common.action.disable' : 'common.action.enable',
      icon: row.status === 'enabled' ? 'TurnOff' : 'Open',
      perm: 'admin:api_key:edit',
    },
  ]
}

function onRowAction(key: string, row: ApiKeyItem) {
  if (key === 'detail') openDetail(row)
  else if (key === 'logs') openLogs(row)
  else if (key === 'edit') openEdit(row)
  else if (key === 'rotate') void doRotate(row)
  else if (key === 'toggle') void doToggle(row)
}

function permLabel(code: string) {
  return code === '*' ? t('admin.apiKey.permissionsAll') : code
}

/* ---------------- 权限目录 ---------------- */

const permissionOptions = ref<ApiKeyPermissionOption[]>([])
const wildcardAllowed = ref(false)

async function loadPermissions() {
  try {
    const data = await apiKeyPermissions()
    permissionOptions.value = data.items ?? []
    wildcardAllowed.value = Boolean(data.wildcardAllowed)
  } catch {
    permissionOptions.value = []
    wildcardAllowed.value = false
  }
}

/* ---------------- 新建 / 编辑 ---------------- */

const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const saving = ref(false)
const formRef = ref<FormInstance>()
const form = reactive({
  name: '',
  ownerId: null as number | null,
  permissions: [] as string[],
  rateLimitPerMinute: 60,
  rateLimitPerDay: 0,
  expiresAt: '',
  remark: '',
})

const dialogTitle = ref('')

function openCreate() {
  editingId.value = null
  dialogTitle.value = t('admin.apiKey.create')
  Object.assign(form, {
    name: '',
    ownerId: null,
    permissions: [],
    rateLimitPerMinute: 60,
    rateLimitPerDay: 0,
    expiresAt: '',
    remark: '',
  })
  dialogVisible.value = true
}

function openEdit(row: ApiKeyItem) {
  editingId.value = row.id
  dialogTitle.value = t('admin.apiKey.edit')
  Object.assign(form, {
    name: row.name,
    ownerId: row.ownerId,
    permissions: [...(row.permissions ?? [])],
    rateLimitPerMinute: row.rateLimitPerMinute ?? 0,
    rateLimitPerDay: row.rateLimitPerDay ?? 0,
    expiresAt: row.expiresAt || '',
    remark: row.remark ?? '',
  })
  dialogVisible.value = true
}

async function save() {
  if (!formRef.value) return
  const ok = await formRef.value.validate().catch(() => false)
  if (!ok) return
  saving.value = true
  try {
    const payload = {
      name: form.name.trim(),
      permissions: [...form.permissions],
      rateLimitPerMinute: Number(form.rateLimitPerMinute) || 0,
      rateLimitPerDay: Number(form.rateLimitPerDay) || 0,
      expiresAt: form.expiresAt || null,
      remark: form.remark,
      ...(form.ownerId != null ? { ownerId: Number(form.ownerId) } : {}),
    }
    if (editingId.value) {
      await updateApiKey(editingId.value, payload)
      ElMessage.success(t('common.message.saveSuccess'))
    } else {
      const res = await createApiKey(payload)
      showRawKey(res.item.name, res.key)
    }
    dialogVisible.value = false
    list.refresh()
    await refreshCounts()
  } catch {
    /* http 已提示 */
  } finally {
    saving.value = false
  }
}

/* ---------------- 明文 Key 弹窗 ---------------- */

const rawVisible = ref(false)
const rawKey = ref('')
const rawKeyName = ref('')

function showRawKey(name: string, key: string) {
  rawKey.value = key
  rawKeyName.value = name
  rawVisible.value = true
}

async function copyRawKey() {
  try {
    await navigator.clipboard.writeText(rawKey.value)
    ElMessage.success(t('common.message.copySuccess'))
  } catch {
    ElMessage.warning(t('admin.apiKey.copyFailed'))
  }
}

/* ---------------- 轮换 / 启停 ---------------- */

async function doRotate(row: ApiKeyItem) {
  try {
    await ElMessageBox.confirm(
      t('admin.apiKey.rotateConfirm', { name: row.name }),
      t('common.action.confirm'),
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    const res = await rotateApiKey(row.id)
    showRawKey(res.item.name, res.key)
    list.refresh()
  } catch {
    /* http 已提示 */
  }
}

async function doToggle(row: ApiKeyItem) {
  const target = row.status === 'enabled' ? 'disabled' : 'enabled'
  const message =
    target === 'disabled'
      ? t('admin.apiKey.disableConfirm', { name: row.name })
      : t('admin.apiKey.enableConfirm', { name: row.name })
  try {
    await ElMessageBox.confirm(message, t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await updateApiKey(row.id, { status: target })
    ElMessage.success(t('common.message.saveSuccess'))
    list.refresh()
    await refreshCounts()
  } catch {
    /* http 已提示 */
  }
}

/* ---------------- 详情（删除只在详情页） ---------------- */

const detailVisible = ref(false)
const detail = ref<ApiKeyItem | null>(null)

function openDetail(row: ApiKeyItem) {
  detail.value = row
  detailVisible.value = true
}

async function onDeleted() {
  detailVisible.value = false
  detail.value = null
  list.refresh()
  await refreshCounts()
}

/* ---------------- 调用历史 ---------------- */

const logsVisible = ref(false)
const logsTarget = ref<ApiKeyItem | null>(null)
const logsLoading = ref(false)
const logs = ref<ApiKeyLogItem[]>([])
const logsTotal = ref(0)
const logsPage = ref(1)
const logsSize = ref(20)
const logsQuery = reactive({ q: '' })

const logColumns: ListColumn[] = [
  { prop: 'createTime', labelKey: 'admin.apiKey.callTime', width: 170 },
  { prop: 'method', labelKey: 'admin.apiKey.callMethod', width: 90 },
  { prop: 'path', labelKey: 'admin.apiKey.callPath', minWidth: 220 },
  { prop: 'statusCode', labelKey: 'admin.apiKey.callStatus', width: 90 },
  { prop: 'durationMs', labelKey: 'admin.apiKey.callDuration', width: 100 },
  { prop: 'clientIp', labelKey: 'admin.apiKey.callIp', width: 140 },
  { prop: 'traceId', labelKey: 'admin.apiKey.callTrace', width: 150 },
]

async function loadLogs() {
  if (!logsTarget.value) return
  logsLoading.value = true
  try {
    const data = await listApiKeyLogs(logsTarget.value.id, {
      page: logsPage.value,
      size: logsSize.value,
      q: logsQuery.q || undefined,
    })
    logs.value = data.items ?? []
    logsTotal.value = data.total ?? 0
  } catch {
    logs.value = []
    logsTotal.value = 0
  } finally {
    logsLoading.value = false
  }
}

function openLogs(row: ApiKeyItem) {
  logsTarget.value = row
  logsVisible.value = true
  logsPage.value = 1
  logsQuery.q = ''
  void loadLogs()
}

function searchLogs() {
  logsPage.value = 1
  void loadLogs()
}

function setLogsPage(p: number) {
  logsPage.value = p
  void loadLogs()
}

function setLogsSize(s: number) {
  logsSize.value = s
  logsPage.value = 1
  void loadLogs()
}

const fetchOwners = async (q: string) => {
  const rows = await userOptions(q || undefined)
  return rows.map((u) => ({ id: u.id, label: u.label, sub: u.sub ?? '' }))
}

onMounted(() => {
  void refreshCounts()
  void loadPermissions()
})
</script>

<template>
  <ListPage :title="t('menu.apiKeys')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'admin:api_key:create'" type="primary" @click="openCreate">
        {{ t('admin.apiKey.create') }}
      </el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="onSearch" @reset="onReset" />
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
        <template #permissions="{ row }">
          <template v-if="row.permissions?.length">
            <el-tag v-for="p in row.permissions.slice(0, 2)" :key="p" size="small" class="perm-tag">
              {{ permLabel(String(p)) }}
            </el-tag>
            <el-tag v-if="row.permissions.length > 2" size="small" type="info" class="perm-tag">
              +{{ row.permissions.length - 2 }}
            </el-tag>
          </template>
          <span v-else>-</span>
        </template>
        <template #rate="{ row }">
          <div class="rate-cell">
            <span>{{ row.rateLimitPerMinute ? `${row.rateLimitPerMinute}/min` : t('admin.apiKey.unlimited') }}</span>
            <span class="rate-day">
              {{ row.rateLimitPerDay ? `${row.rateLimitPerDay}/day` : t('admin.apiKey.unlimited') }}
            </span>
          </div>
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="common.status" />
          <el-tag v-if="row.expired" size="small" type="danger" class="expired-tag">
            {{ t('admin.apiKey.expired') }}
          </el-tag>
        </template>
        <template #lastUsedAt="{ row }">{{ row.lastUsedAt || '-' }}</template>
        <template #expiresAt="{ row }">{{ row.expiresAt || t('admin.apiKey.noExpiry') }}</template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="180"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar
                :actions="rowActions(row as ApiKeyItem)"
                :max-inline="4"
                @select="(k: string) => onRowAction(k, row as ApiKeyItem)"
              />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 新建 / 编辑 -->
  <el-dialog v-model="dialogVisible" :title="dialogTitle" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form ref="formRef" :model="form" label-width="130px">
      <el-form-item
        :label="t('admin.apiKey.name')"
        prop="name"
        :rules="[{ required: true, message: t('common.form.required') }]"
      >
        <el-input v-model="form.name" :maxlength="64" :placeholder="t('admin.apiKey.namePlaceholder')" />
      </el-form-item>
      <el-form-item :label="t('admin.apiKey.owner')">
        <RemoteSelect
          v-model="form.ownerId"
          :fetch="fetchOwners"
          :placeholder="t('admin.apiKey.ownerPlaceholder')"
        />
      </el-form-item>
      <el-form-item :label="t('admin.apiKey.permissions')">
        <el-select
          v-model="form.permissions"
          multiple
          filterable
          collapse-tags
          collapse-tags-tooltip
          style="width: 100%"
          :placeholder="t('admin.apiKey.permissionsPlaceholder')"
        >
          <el-option
            v-if="wildcardAllowed"
            :label="t('admin.apiKey.permissionsAll')"
            value="*"
          />
          <el-option
            v-for="p in permissionOptions"
            :key="p.code"
            :label="`${p.label} (${p.code})`"
            :value="p.code"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('admin.apiKey.rateLimit')">
        <div class="rate-inputs">
          <span class="rate-label">{{ t('admin.apiKey.perMinute') }}</span>
          <el-input-number v-model="form.rateLimitPerMinute" :min="0" :max="100000" size="small" />
          <span class="rate-label">{{ t('admin.apiKey.perDay') }}</span>
          <el-input-number v-model="form.rateLimitPerDay" :min="0" :max="1000000" size="small" />
        </div>
        <div class="form-tip">{{ t('admin.apiKey.rateTip') }}</div>
      </el-form-item>
      <el-form-item :label="t('admin.apiKey.expiresAt')">
        <el-date-picker
          v-model="form.expiresAt"
          type="datetime"
          value-format="YYYY-MM-DD HH:mm:ss"
          :placeholder="t('admin.apiKey.expiresPlaceholder')"
          style="width: 100%"
        />
      </el-form-item>
      <el-form-item :label="t('common.form.remark')">
        <el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="255" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <!-- 明文 Key（只显示一次） -->
  <el-dialog v-model="rawVisible" :title="t('admin.apiKey.rawKeyTitle')" width="var(--bs-layout-dialog-md)" append-to-body>
    <div class="raw-body">
      <el-alert :title="t('admin.apiKey.rawKeyHint')" type="warning" :closable="false" show-icon />
      <div class="raw-name">{{ rawKeyName }}</div>
      <el-input :model-value="rawKey" readonly>
        <template #append>
          <el-button @click="copyRawKey">{{ t('admin.apiKey.copy') }}</el-button>
        </template>
      </el-input>
    </div>
    <template #footer>
      <el-button type="primary" @click="rawVisible = false">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>

  <!-- 详情 -->
  <el-drawer v-model="detailVisible" :title="t('admin.apiKey.detail')" size="var(--bs-layout-drawer-md)" append-to-body>
    <div v-if="detail" class="detail-body">
      <el-descriptions :column="1" border size="small">
        <el-descriptions-item :label="t('admin.apiKey.name')">{{ detail.name }}</el-descriptions-item>
        <el-descriptions-item :label="t('admin.apiKey.keyPrefix')">
          <code>{{ detail.keyPrefix }}...</code>
        </el-descriptions-item>
        <el-descriptions-item :label="t('admin.apiKey.owner')">{{ detail.ownerName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('admin.apiKey.permissions')">
          <div class="perm-list">
            <el-tag v-for="p in detail.permissions" :key="p" size="small">{{ permLabel(p) }}</el-tag>
            <span v-if="!detail.permissions.length">-</span>
          </div>
        </el-descriptions-item>
        <el-descriptions-item :label="t('admin.apiKey.rateLimit')">
          {{ detail.rateLimitPerMinute ? `${detail.rateLimitPerMinute}/min` : t('admin.apiKey.unlimited') }} ·
          {{ detail.rateLimitPerDay ? `${detail.rateLimitPerDay}/day` : t('admin.apiKey.unlimited') }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('common.form.status')">
          <StatusTag :status="String(detail.status)" i18n-prefix="common.status" />
        </el-descriptions-item>
        <el-descriptions-item :label="t('admin.apiKey.expiresAt')">
          {{ detail.expiresAt || t('admin.apiKey.noExpiry') }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('admin.apiKey.lastUsedAt')">
          {{ detail.lastUsedAt || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('admin.apiKey.lastUsedIp')">{{ detail.lastUsedIp || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('admin.apiKey.createdByName')">
          {{ detail.createdByName || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('common.form.createTime')">{{ detail.createTime }}</el-descriptions-item>
        <el-descriptions-item :label="t('common.form.remark')">{{ detail.remark || '-' }}</el-descriptions-item>
      </el-descriptions>

      <DangerZone
        :title="detail.name"
        :remove="() => deleteApiKey(detail!.id)"
        @done="onDeleted"
      />
    </div>
  </el-drawer>

  <!-- 调用历史 -->
  <el-drawer
    v-model="logsVisible"
    :title="`${t('admin.apiKey.logsTitle')} · ${logsTarget?.name || ''}`"
    size="var(--bs-layout-drawer-lg)"
    append-to-body
  >
    <div class="logs-body">
      <div class="logs-toolbar">
        <el-input
          v-model="logsQuery.q"
          clearable
          :placeholder="t('common.action.search')"
          style="width: 240px"
          @keyup.enter="searchLogs"
          @clear="searchLogs"
        />
        <el-button type="primary" plain @click="searchLogs">{{ t('common.action.search') }}</el-button>
      </div>
      <ListTable
        :columns="logColumns"
        :data="logs"
        :loading="logsLoading"
        :total="logsTotal"
        :page="logsPage"
        :size="logsSize"
        row-key="id"
        @update:page="setLogsPage"
        @update:size="setLogsSize"
      >
        <template #statusCode="{ row }">
          <el-tag size="small" :type="Number(row.statusCode) >= 400 ? 'danger' : 'success'">
            {{ row.statusCode }}
          </el-tag>
        </template>
      </ListTable>
    </div>
  </el-drawer>
</template>

<style scoped>
.perm-tag {
  margin-right: var(--bs-space-1);
}

.expired-tag {
  margin-left: var(--bs-space-1);
}

.rate-cell {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
}

.rate-day {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.rate-inputs {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

.rate-label {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.form-tip {
  width: 100%;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.raw-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.raw-name {
  font-weight: 600;
}

.detail-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-4);
}

.perm-list {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1);
}

.logs-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.logs-toolbar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}
</style>
