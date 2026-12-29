<script setup lang="ts">
/**
 * 集成连接配置（`intg_link`）。
 *
 * 企微与邮件连接已接入真实通道：列表同时展示「代码已接入 / 凭据就绪 / 连接启用」综合可用状态，
 * 支持对启用的连接做「测试发送」即时验证通道（不经过队列，结果写入连接测试留痕）。
 *
 * `linkKey` 是任务表里的**软引用键**，编辑时不允许改（改了历史任务就指向不存在的连接），
 * 所以编辑必须原样回传它，并带上详情里的 `version` 做乐观锁。
 */
import { computed, reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import UserSelect from '@/components/form/UserSelect.vue'
import { useListPage } from '@/composables/useListPage'
import { useRowBusy } from '@/composables/useRowBusy'
import { useIsMobile } from '@/composables/useIsMobile'
import {
  INTG_DIRECTIONS,
  INTG_LINK_STATUSES,
  createLink,
  deleteLink,
  linkCounts,
  listLinks,
  updateLink,
  testLink,
} from '@/api/integration'
import type { IntgLink } from '@/api/types'

defineOptions({ name: 'LinkList' })

const { t } = useI18n()
const { isMobile } = useIsMobile()
const busy = useRowBusy()

const NS = 'integration.link'

const searchModel = ref<Record<string, unknown>>({ q: '', system: '', direction: '' })

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 240 },
  { key: 'system', labelKey: `${NS}.field.system`, width: 150 },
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
  ...INTG_LINK_STATUSES.map((s) => ({ value: s, labelKey: `${NS}.status.${s}`, count: 0 })),
])

const list = useListPage<IntgLink>({
  fetch: async (params) => {
    const data = await listLinks(params)
    void loadCounts()
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
})

async function loadCounts() {
  await list.loadCounts(linkCounts, statusTabs.value)
}

const directionOptions = computed(() =>
  INTG_DIRECTIONS.map((code) => ({ value: code, label: t(`${NS}.direction.${code}`) })),
)

function directionLabel(code: unknown): string {
  const c = String(code ?? '')
  if (!c) return '-'
  const key = `${NS}.direction.${c}`
  return t(key) === key ? c : t(key)
}

function applySearch() {
  list.query.q = String(searchModel.value.q ?? '')
  list.query.filters = {
    system: searchModel.value.system ?? '',
    direction: searchModel.value.direction ?? '',
  }
  list.search()
}

function resetSearch() {
  searchModel.value = { q: '', system: '', direction: '' }
  list.reset()
}

const columns: ListColumn[] = [
  { prop: 'linkKey', labelKey: `${NS}.field.link_key`, minWidth: 160, showOverflowTooltip: true, sortable: 'link_key' },
  { prop: 'name', labelKey: `${NS}.field.name`, minWidth: 170, showOverflowTooltip: true },
  { prop: 'system', labelKey: `${NS}.field.system`, width: 130, sortable: 'system' },
  { prop: 'direction', labelKey: `${NS}.field.direction`, width: 130 },
  { prop: 'endpoint', labelKey: `${NS}.field.endpoint`, minWidth: 220, showOverflowTooltip: true },
  { prop: 'adapterReady', labelKey: `${NS}.field.adapter_ready`, width: 110 },
  { prop: 'usable', labelKey: `${NS}.field.usable`, width: 130, slot: 'usable' },
  { prop: 'lastTestResult', labelKey: `${NS}.field.last_test`, minWidth: 190, showOverflowTooltip: true, slot: 'lastTestResult' },
  { prop: 'status', labelKey: 'common.form.status', width: 110, sortable: 'status' },
  { prop: 'lastSyncAt', labelKey: `${NS}.field.last_sync_at`, width: 170 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

/* ---------------- 新建 / 编辑 ---------------- */

const dialog = reactive({
  visible: false,
  mode: 'create' as 'create' | 'edit',
  id: 0,
  version: 0,
  saving: false,
})

const form = reactive({
  linkKey: '',
  name: '',
  system: '',
  direction: 'outbound',
  endpoint: '',
  status: 'disabled',
  remark: '',
})

function openCreate() {
  dialog.mode = 'create'
  dialog.id = 0
  dialog.version = 0
  form.linkKey = ''
  form.name = ''
  form.system = ''
  form.direction = 'outbound'
  form.endpoint = ''
  form.status = 'disabled'
  form.remark = ''
  dialog.visible = true
}

function openEdit(row: IntgLink) {
  dialog.mode = 'edit'
  dialog.id = row.id
  dialog.version = row.version
  form.linkKey = row.linkKey
  form.name = row.name
  form.system = row.system
  form.direction = row.direction
  form.endpoint = row.endpoint
  form.status = row.status
  form.remark = row.remark
  dialog.visible = true
}

async function save() {
  if (!form.linkKey.trim()) {
    ElMessage.warning(t('common.ledger.requiredMissing', { fields: t(`${NS}.field.link_key`) }))
    return
  }
  dialog.saving = true
  try {
    const payload: Record<string, unknown> = {
      linkKey: form.linkKey.trim(),
      name: form.name.trim(),
      system: form.system.trim(),
      direction: form.direction,
      endpoint: form.endpoint.trim(),
      status: form.status,
      remark: form.remark.trim(),
    }
    if (dialog.mode === 'create') {
      await createLink(payload)
      ElMessage.success(t('common.message.createSuccess'))
      dialog.visible = false
    } else {
      // 连接键不允许改，但必须原样回传；带 version 做乐观锁
      await updateLink(dialog.id, { ...payload, version: dialog.version })
      ElMessage.success(t('common.message.updateSuccess'))
      dialog.visible = false
    }
    list.refresh()
  } catch {
    /* http 已提示（撞键 / 乐观锁失败等），弹窗保持打开 */
  } finally {
    dialog.saving = false
  }
}

/* ---------------- 行内动作 ---------------- */

function rowActions(row: IntgLink): ActionItem[] {
  return [
    { key: 'edit', tip: 'common.action.edit', perm: 'integration:link:edit' },
    {
      key: 'test',
      tip: `${NS}.testSend`,
      icon: 'Promotion',
      perm: 'integration:link:edit',
      disabled: !['wecom', 'email'].includes(row.linkKey),
    },
    {
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'integration:link:delete',
      danger: true,
      // 0.53.0：删除走全局「影响评估 + 确认」弹窗（先 dry_run，再进回收站）
      dangerRequest: () => ({
        title: pickTitle(row),
        remove: () => deleteLink(row.id),
        onDone: async () => {
          await list.refresh()
        },
      }),
    },
  ]
}

const testDialog = reactive({
  visible: false,
  saving: false,
  row: null as IntgLink | null,
  toEmail: '',
  userId: undefined as number | undefined,
})

function openTest(row: IntgLink) {
  testDialog.row = row
  testDialog.toEmail = ''
  testDialog.userId = undefined
  testDialog.visible = true
}

async function submitTest() {
  if (!testDialog.row) return
  if (testDialog.row.linkKey === 'email' && !testDialog.toEmail.trim()) {
    ElMessage.warning(t(`${NS}.testNeedEmail`))
    return
  }
  if (testDialog.row.linkKey === 'wecom' && !testDialog.userId) {
    ElMessage.warning(t(`${NS}.testNeedUser`))
    return
  }
  testDialog.saving = true
  try {
    const res = await testLink(testDialog.row.id, {
      toEmail: testDialog.row.linkKey === 'email' ? testDialog.toEmail.trim() : undefined,
      userId: testDialog.row.linkKey === 'wecom' ? testDialog.userId : undefined,
    })
    ElMessage.success(res.message || t(`${NS}.testOk`))
    testDialog.visible = false
    list.refresh()
  } catch {
    /* http 已提示，关闭弹窗并刷新以显示失败留痕 */
    list.refresh()
  } finally {
    testDialog.saving = false
  }
}

async function onRowAction(key: string, row: IntgLink) {
  if (key === 'test') {
    openTest(row)
    return
  }
  if (key === 'edit') {
    openEdit(row)
    return
  }
  if (key === 'delete') {
    try {
      await busy.run(`del-${row.id}`, async () => {
        await deleteLink(row.id)
        ElMessage.success(t('common.message.deleteSuccess'))
        list.refresh()
      })
    } catch {
      /* http 已提示 */
    }
  }
}

const dialogTitle = computed(() =>
  dialog.mode === 'create' ? t(`${NS}.create`) : t(`${NS}.edit`),
)
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="list.loading.value">
    <template #actions>
      <span v-permission="'integration:link:create'">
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
        <template #usable="{ row }">
          <el-tooltip :content="row.unreadyReason || row.lastTestResult || ''" placement="top" :disabled="row.usable">
            <el-tag size="small" effect="light" round :type="row.usable ? 'success' : (row.configReady ? 'warning' : 'info')">
              {{ row.usable ? t(`${NS}.usableYes`) : t(`${NS}.usableNo`) }}
            </el-tag>
          </el-tooltip>
        </template>
        <template #lastTestResult="{ row }">{{ row.lastTestResult || '-' }}</template>
        <template #adapterReady="{ row }">
          <el-tag size="small" effect="light" round :type="row.adapterReady ? 'success' : 'info'">
            {{ row.adapterReady ? t(`${NS}.adapterReady`) : t(`${NS}.adapterNotReady`) }}
          </el-tag>
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" :i18n-prefix="`${NS}.status`" />
        </template>
        <template #lastSyncAt="{ row }">{{ row.lastSyncAt || '-' }}</template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="110"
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

  <el-dialog
    v-model="dialog.visible"
    :title="dialogTitle"
    width="var(--bs-layout-dialog-lg)"
    append-to-body
    destroy-on-close
  >
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '120px'">
      <el-row :gutter="16">
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t(`${NS}.field.link_key`)" required>
            <el-input
              v-model="form.linkKey"
              :disabled="dialog.mode === 'edit'"
              maxlength="64"
            />
          </el-form-item>
        </el-col>
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t(`${NS}.field.name`)">
            <el-input v-model="form.name" maxlength="120" />
          </el-form-item>
        </el-col>
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t(`${NS}.field.system`)">
            <el-input v-model="form.system" maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t(`${NS}.field.direction`)">
            <el-select v-model="form.direction" style="width: 100%">
              <el-option
                v-for="o in directionOptions"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t(`${NS}.field.endpoint`)">
            <el-input v-model="form.endpoint" maxlength="255" />
          </el-form-item>
        </el-col>
        <el-col :span="isMobile ? 24 : 12">
          <el-form-item :label="t('common.form.status')">
            <el-select v-model="form.status" style="width: 100%">
              <el-option
                v-for="s in INTG_LINK_STATUSES"
                :key="s"
                :label="t(`${NS}.status.${s}`)"
                :value="s"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t(`${NS}.field.remark`)">
            <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="255" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>

    <el-alert
      v-if="dialog.mode === 'edit'"
      :title="t(`${NS}.editTip`)"
      type="info"
      :closable="false"
    />

    <template #footer>
      <el-button @click="dialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="dialog.saving" @click="save">
        {{ t('common.action.save') }}
      </el-button>
    </template>
  </el-dialog>

  <el-dialog
    v-model="testDialog.visible"
    :title="t(`${NS}.testDialogTitle`)"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
    destroy-on-close
  >
    <template v-if="testDialog.row">
      <el-alert
        :title="testDialog.row.linkKey === 'email' ? t(`${NS}.testEmailTip`) : t(`${NS}.testWecomTip`)"
        type="info"
        :closable="false"
        class="test-tip"
      />
      <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '110px'">
        <el-form-item v-if="testDialog.row.linkKey === 'email'" :label="t(`${NS}.field.toEmail`)" required>
          <el-input v-model="testDialog.toEmail" inputmode="email" :placeholder="t(`${NS}.emailPlaceholder`)" />
        </el-form-item>
        <el-form-item v-if="testDialog.row.linkKey === 'wecom'" :label="t(`${NS}.field.userId`)" required>
          <UserSelect v-model="testDialog.userId" />
        </el-form-item>
      </el-form>
      <div v-if="testDialog.row.lastTestResult" class="last-test">
        {{ t(`${NS}.lastTestLabel`) }}: {{ testDialog.row.lastTestAt || '-' }} · {{ testDialog.row.lastTestResult }}
      </div>
    </template>
    <template #footer>
      <el-button @click="testDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="testDialog.saving" @click="submitTest">
        {{ t(`${NS}.sendTest`) }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.test-tip {
  margin-bottom: var(--bs-space-3);
}

.last-test {
  margin-top: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
