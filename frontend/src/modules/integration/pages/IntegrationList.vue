<script setup lang="ts">
/**
 * 集成执行任务（`intg_job`）—— 对外推送的**留痕**。
 *
 * - **没有删除端点**：任务是对外推送的执行记录，失败原因本身就是要留的东西；
 * - 任务可由业务 Outbox 自动幂等登记，也可手工登记；开启后台 worker 后每 60s 自动消费排队任务；
 * - 也可点「重试」立即同步走真实企微/SMTP 通道执行，失败原因与错误分类落库留痕；
 * - 「桩执行」是联调期的人工出口：显式标成 `done`，结果里永远带 `{"stub": true}`（假成功可查）。
 */
import { computed, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import { useRowBusy } from '@/composables/useRowBusy'
import { useIsMobile } from '@/composables/useIsMobile'
import {
  INTG_DIRECTIONS,
  INTG_JOB_STATUSES,
  createJob,
  getJob,
  jobCounts,
  listJobs,
  retryJob,
  stubJob,
} from '@/api/integration'
import type { IntgJob } from '@/api/types'

defineOptions({ name: 'IntegrationList' })

const { t } = useI18n()
const { isMobile } = useIsMobile()
const busy = useRowBusy()

const NS = 'integration.job'

const searchModel = ref<Record<string, unknown>>({ q: '', link_key: '', biz_type: '', direction: '' })

const directionOptions = computed(() =>
  INTG_DIRECTIONS.map((code) => ({ value: code, label: t(`${NS}.direction.${code}`) })),
)

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 240 },
  { key: 'link_key', labelKey: `${NS}.field.link_key`, width: 150 },
  { key: 'biz_type', labelKey: `${NS}.field.biz_type`, width: 150 },
  {
    key: 'direction',
    labelKey: `${NS}.field.direction`,
    type: 'select',
    options: directionOptions.value,
    width: 150,
  },
])

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  ...INTG_JOB_STATUSES.map((s) => ({ value: s, labelKey: `${NS}.status.${s}`, count: 0 })),
])

const list = useListPage<IntgJob>({
  fetch: async (params) => {
    const data = await listJobs(params)
    void loadCounts()
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
})

async function loadCounts() {
  await list.loadCounts(jobCounts, statusTabs.value)
}

function applySearch() {
  list.query.q = String(searchModel.value.q ?? '')
  list.query.filters = {
    link_key: searchModel.value.link_key ?? '',
    biz_type: searchModel.value.biz_type ?? '',
    direction: searchModel.value.direction ?? '',
  }
  list.search()
}

function resetSearch() {
  searchModel.value = { q: '', link_key: '', biz_type: '', direction: '' }
  list.reset()
}

function directionLabel(code: unknown): string {
  const c = String(code ?? '')
  if (!c) return '-'
  const key = `${NS}.direction.${c}`
  return t(key) === key ? c : t(key)
}

const columns: ListColumn[] = [
  { prop: 'linkKey', labelKey: `${NS}.field.link_key`, minWidth: 150, showOverflowTooltip: true },
  { prop: 'direction', labelKey: `${NS}.field.direction`, width: 130 },
  { prop: 'bizType', labelKey: `${NS}.field.biz_type`, width: 130 },
  { prop: 'bizNo', labelKey: `${NS}.field.biz_no`, minWidth: 160, showOverflowTooltip: true },
  { prop: 'status', labelKey: 'common.form.status', width: 150, sortable: 'status', slot: 'status' },
  { prop: 'errorKind', labelKey: `${NS}.field.error_kind`, width: 120, slot: 'errorKind' },
  { prop: 'attempt', labelKey: `${NS}.field.attempt`, width: 120, sortable: 'attempt' },
  { prop: 'nextRetryAt', labelKey: `${NS}.field.next_retry_at`, width: 170, slot: 'nextRetryAt' },
  { prop: 'lastError', labelKey: `${NS}.field.last_error`, minWidth: 220, showOverflowTooltip: true },
  { prop: 'requestedBy', labelKey: `${NS}.field.requested_by`, width: 130 },
  { prop: 'finishedAt', labelKey: `${NS}.field.finished_at`, width: 170, sortable: 'finished_at' },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 170, sortable: 'create_time' },
]

/* ---------------- 新建 ---------------- */

const createDialog = reactive({ visible: false, saving: false })
const createForm = reactive({
  linkKey: '',
  direction: 'outbound',
  bizType: '',
  bizNo: '',
  payload: '',
  maxAttempts: 3,
})

function openCreate() {
  createForm.linkKey = ''
  createForm.direction = 'outbound'
  createForm.bizType = ''
  createForm.bizNo = ''
  createForm.payload = ''
  createForm.maxAttempts = 3
  createDialog.visible = true
}

async function saveCreate() {
  if (!createForm.linkKey.trim()) {
    ElMessage.warning(t('common.ledger.requiredMissing', { fields: t(`${NS}.field.link_key`) }))
    return
  }
  createDialog.saving = true
  try {
    await createJob({
      linkKey: createForm.linkKey.trim(),
      direction: createForm.direction,
      bizType: createForm.bizType.trim(),
      bizNo: createForm.bizNo.trim(),
      payload: createForm.payload.trim(),
      maxAttempts: createForm.maxAttempts,
    })
    ElMessage.success(t('common.message.createSuccess'))
    createDialog.visible = false
    list.refresh()
  } catch {
    /* http 已提示 */
  } finally {
    createDialog.saving = false
  }
}

/* ---------------- 详情 ---------------- */

const detailDialog = reactive({ visible: false, loading: false, row: null as IntgJob | null })

async function openDetail(row: IntgJob) {
  detailDialog.visible = true
  detailDialog.loading = true
  detailDialog.row = row
  try {
    detailDialog.row = await getJob(row.id)
  } catch {
    /* http 已提示；保留列表行快照 */
  } finally {
    detailDialog.loading = false
  }
}

/* ---------------- 行内动作 ---------------- */

function rowActions(row: IntgJob): ActionItem[] {
  const acts: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail', icon: 'View' }]
  if (row.status === 'queued' || row.status === 'failed') {
    acts.push({
      key: 'retry',
      tip: `${NS}.retry`,
      icon: 'RefreshLeft',
      perm: 'integration:job:retry',
      loading: busy.isBusy(`retry-${row.id}`),
    })
  }
  if (row.status !== 'done') {
    acts.push({
      key: 'stub',
      tip: `${NS}.stub`,
      icon: 'VideoPlay',
      perm: 'integration:job:stub',
      confirm: `${NS}.stubConfirm`,
      loading: busy.isBusy(`stub-${row.id}`),
    })
  }
  return acts
}

async function onRowAction(key: string, row: IntgJob) {
  if (key === 'detail') {
    await openDetail(row)
    return
  }
  // 重试必然失败（适配器未启用），但失败留痕必须能看见 → 无论成败都刷新列表
  try {
    if (key === 'retry') {
      await busy.run(`retry-${row.id}`, async () => {
        await retryJob(row.id)
        ElMessage.success(t('common.message.operationSuccess'))
      })
    } else if (key === 'stub') {
      await busy.run(`stub-${row.id}`, async () => {
        await stubJob(row.id)
        ElMessage.success(t('common.message.operationSuccess'))
      })
    }
  } catch {
    /* http 已提示（未接通的适配器 / 超出最大尝试次数） */
  } finally {
    list.refresh()
  }
}
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="list.loading.value">
    <template #actions>
      <span v-permission="'integration:job:create'">
        <el-button type="primary" size="small" @click="openCreate">
          {{ t(`${NS}.create`) }}
        </el-button>
      </span>
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="applySearch"
        @reset="resetSearch"
      />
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
        <template #direction="{ row }">{{ directionLabel(row.direction) }}</template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" :i18n-prefix="`${NS}.status`" />
          <el-tag v-if="row.isStub" type="warning" size="small" effect="light" round class="stub-tag">
            {{ t(`${NS}.isStubTag`) }}
          </el-tag>
        </template>
        <template #errorKind="{ row }">
          <el-tag v-if="row.errorKind" size="small" :type="row.errorKind === 'uncertain' ? 'danger' : 'info'" effect="plain">
            {{ t(`${NS}.errorKind.${row.errorKind}`) }}
          </el-tag>
          <span v-else>-</span>
        </template>
        <template #nextRetryAt="{ row }">{{ row.nextRetryAt || '-' }}</template>
        <template #attempt="{ row }">{{ row.attempt }} / {{ row.maxAttempts }}</template>
        <template #lastError="{ row }">{{ row.lastError || '-' }}</template>
        <template #finishedAt="{ row }">{{ row.finishedAt || '-' }}</template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="120"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
        <template #cardFooter="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(k) => onRowAction(k, row)" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 新建任务 -->
  <el-dialog
    v-model="createDialog.visible"
    :title="t(`${NS}.create`)"
    width="var(--bs-layout-dialog-lg)"
    append-to-body
    destroy-on-close
  >
    <el-alert :title="t(`${NS}.createTip`)" type="info" :closable="false" class="intg-hint" />
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '120px'">
      <el-row :gutter="16">
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t(`${NS}.field.link_key`)" required>
            <el-input v-model="createForm.linkKey" maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t(`${NS}.field.direction`)">
            <el-select v-model="createForm.direction" style="width: 100%">
              <el-option
                v-for="o in directionOptions"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t(`${NS}.field.biz_type`)">
            <el-input v-model="createForm.bizType" maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t(`${NS}.field.biz_no`)">
            <el-input v-model="createForm.bizNo" maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t(`${NS}.field.max_attempts`)">
            <el-input-number
              v-model="createForm.maxAttempts"
              :min="1"
              :max="10"
              :precision="0"
              controls-position="right"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t(`${NS}.field.payload`)">
            <el-input v-model="createForm.payload" type="textarea" :rows="3" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>

    <template #footer>
      <el-button @click="createDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="createDialog.saving" @click="saveCreate">
        {{ t('common.action.save') }}
      </el-button>
    </template>
  </el-dialog>

  <!-- 任务详情 -->
  <el-dialog
    v-model="detailDialog.visible"
    :title="t(`${NS}.detail`)"
    width="var(--bs-layout-dialog-lg)"
    append-to-body
    destroy-on-close
  >
    <div v-loading="detailDialog.loading">
      <el-descriptions v-if="detailDialog.row" :column="isMobile ? 1 : 2" border>
        <el-descriptions-item :label="t(`${NS}.field.link_key`)">
          {{ detailDialog.row.linkKey }}
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.direction`)">
          {{ directionLabel(detailDialog.row.direction) }}
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.biz_type`)">
          {{ detailDialog.row.bizType || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.biz_no`)">
          {{ detailDialog.row.bizNo || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('common.form.status')">
          <StatusTag :status="detailDialog.row.status" :i18n-prefix="`${NS}.status`" />
          <el-tag v-if="detailDialog.row.isStub" type="warning" size="small" class="stub-tag">
            {{ t(`${NS}.isStubTag`) }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.error_kind`)">
          {{ detailDialog.row.errorKind ? t(`${NS}.errorKind.${detailDialog.row.errorKind}`) : '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.next_retry_at`)">
          {{ detailDialog.row.nextRetryAt || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.attempt`)">
          {{ detailDialog.row.attempt }} / {{ detailDialog.row.maxAttempts }}
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.requested_by`)">
          {{ detailDialog.row.requestedBy || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.finished_at`)">
          {{ detailDialog.row.finishedAt || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.payload`)" :span="2">
          <pre class="intg-pre">{{ detailDialog.row.payload || '-' }}</pre>
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.last_error`)" :span="2">
          <pre class="intg-pre intg-pre--error">{{ detailDialog.row.lastError || '-' }}</pre>
        </el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.field.result`)" :span="2">
          <pre class="intg-pre">{{ detailDialog.row.result || '-' }}</pre>
        </el-descriptions-item>
      </el-descriptions>
    </div>

    <template #footer>
      <el-button @click="detailDialog.visible = false">{{ t('common.action.close') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.intg-hint {
  margin-bottom: var(--bs-space-3);
}

.intg-pre {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
  font-family: var(--bs-font-family-mono, monospace);
  color: var(--bs-color-fg-default);
}

.intg-pre--error {
  color: var(--bs-color-semantic-danger);
}

.stub-tag {
  margin-left: var(--bs-space-1);
}
</style>
