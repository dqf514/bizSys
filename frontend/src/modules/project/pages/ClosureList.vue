<script setup lang="ts">
/**
 * 项目结项单列表（模型中心 0.35.0）。
 *
 * 结项三条边全部由审批引擎驱动（`transitions` 恒空），所以本页只有「提交审批」一个主动作：
 * 新建 / 编辑弹窗页脚固定是「保存草稿」+「提交审批」两个按钮。
 *
 * 提交前先过门禁（`project/gates.py`）：门禁未全通过时服务端拒绝（99119），
 * 所以弹窗里选中项目后就把门禁现状拉出来给人看，别让人点了才知道过不去。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ProjectSelect from '../components/ProjectSelect.vue'
import { useListPage } from '@/composables/useListPage'
import { useRowBusy } from '@/composables/useRowBusy'
import { useFlowCapability } from '@/composables/useFlowCapability'
import {
  closureCounts,
  closureGates,
  createClosure,
  deleteClosure,
  listClosures,
  submitClosure,
  updateClosure,
} from '@/api/project'
import type { ClosureGate, ProjectClosure } from '@/api/types'

defineOptions({ name: 'ClosureList' })

const { t } = useI18n()
const router = useRouter()
const busy = useRowBusy()
const { flowEnabled } = useFlowCapability()

const searchModel = ref<Record<string, unknown>>({ q: '' })
const keyword = () => String(searchModel.value.q ?? '') || undefined

const searchFields: SearchField[] = [
  {
    key: 'q',
    labelKey: 'project.closure.searchLabel',
    placeholderKey: 'project.closure.searchPlaceholder',
    width: 260,
  },
]

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'docs_ready', labelKey: 'project.closure.status.docs_ready', count: 0 },
  { value: 'approving', labelKey: 'project.closure.status.approving', count: 0 },
  { value: 'archived', labelKey: 'project.closure.status.archived', count: 0 },
])

const list = useListPage<ProjectClosure>({
  fetch: async (params) => {
    const data = await listClosures({ ...params, q: keyword() })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

async function loadCounts() {
  await list.loadCounts(closureCounts, statusTabs.value)
}

onMounted(() => void loadCounts())

/** 「重置」要连搜索框一起清 —— `useListPage.reset()` 只清它自己的 query */
function onReset() {
  searchModel.value = { q: '' }
  list.reset()
}

const columns: ListColumn[] = [
  { prop: 'projectNo', labelKey: 'project.projectNo', width: 150 },
  { prop: 'closeDate', labelKey: 'project.closure.closeDate', width: 120, sortable: 'close_date' },
  { prop: 'finalRevision', labelKey: 'project.closure.finalRevision', width: 110 },
  { prop: 'archiveList', labelKey: 'project.closure.archiveList', minWidth: 200 },
  { prop: 'statusText', labelKey: 'common.form.status', width: 110, sortable: 'status' },
  { prop: 'archivedAt', labelKey: 'project.closure.archivedAt', width: 160 },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 160, sortable: 'create_time' },
]

function statusTag(status: string): 'success' | 'warning' | 'info' {
  if (status === 'archived') return 'success'
  if (status === 'approving') return 'warning'
  return 'info'
}

/* ---------------- 新建 / 编辑（保存草稿 + 提交审批）---------------- */

const dialog = reactive({ visible: false, loading: false, submitting: false, id: 0 })
const form = reactive({
  projectId: null as number | null,
  closeDate: '',
  archiveList: '',
  finalRevision: '',
  remark: '',
  version: undefined as number | undefined,
})
const gates = ref<ClosureGate[]>([])
const gatesLoading = ref(false)

async function loadGates() {
  if (!form.projectId) {
    gates.value = []
    return
  }
  gatesLoading.value = true
  try {
    const data = await closureGates(form.projectId)
    gates.value = data.items ?? []
  } catch {
    gates.value = []
  } finally {
    gatesLoading.value = false
  }
}

function openCreate() {
  dialog.id = 0
  form.projectId = null
  form.closeDate = ''
  form.archiveList = ''
  form.finalRevision = ''
  form.remark = ''
  form.version = undefined
  gates.value = []
  dialog.visible = true
}

function openEdit(row: ProjectClosure) {
  dialog.id = row.id
  form.projectId = row.projectId
  form.closeDate = row.closeDate
  form.archiveList = row.archiveList
  form.finalRevision = row.finalRevision
  form.remark = row.remark
  form.version = row.version
  gates.value = row.gates ?? []
  dialog.visible = true
  void loadGates()
}

/** `submit=true` → 落库后立即发起审批（门禁未通过时服务端报 99119） */
async function save(submit = false) {
  if (!form.projectId) {
    ElMessage.warning(t('project.closure.projectRequired'))
    return
  }
  const payload = {
    projectId: form.projectId,
    closeDate: form.closeDate || undefined,
    archiveList: form.archiveList,
    finalRevision: form.finalRevision,
    remark: form.remark,
    version: form.version,
  }
  if (submit) dialog.submitting = true
  else dialog.loading = true
  try {
    const saved = dialog.id ? await updateClosure(dialog.id, payload) : await createClosure(payload)
    if (submit) {
      await submitClosure(saved.id)
      ElMessage.success(t('common.message.submitSuccess'))
    } else {
      ElMessage.success(t('common.message.saveSuccess'))
    }
    dialog.visible = false
    list.refresh()
  } catch {
    // 提交被门禁拦下（99119）时单据已落库，刷新一次让列表显示这张草稿
    list.refresh()
  } finally {
    dialog.loading = false
    dialog.submitting = false
  }
}

function openDetail(row: ProjectClosure) {
  void router.push(`/project/closures/${row.id}`)
}

function closureActions(row: ProjectClosure): ActionItem[] {
  const actions: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  // 审批中 / 已归档的单据是证据：服务端拒绝改删（99120），这里直接不渲染按钮
  if (row.status === 'docs_ready') {
    actions.push({ key: 'edit', tip: 'common.action.edit', perm: 'project:closure:edit' })
    actions.push({
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'project:closure:delete',
      danger: true,
      confirm: 'common.message.deleteConfirm',
      loading: busy.isBusy(row.id),
    })
  }
  return actions
}

async function onAction(key: string, row: ProjectClosure) {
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
        await deleteClosure(row.id)
        ElMessage.success(t('common.message.deleteSuccess'))
        list.refresh()
      })
    } catch {
      /* http notifies */
    }
  }
}

const canSubmit = computed(() => flowEnabled('mc_project_closure'))
</script>

<template>
  <ListPage :title="t('project.closure.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'project:closure:create'" type="primary" size="small" @click="openCreate">
        {{ t('project.closure.create') }}
      </el-button>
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
          <el-tag size="small" effect="light" round :type="statusTag(String(row.status))">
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
              <ActionBar :actions="closureActions(row)" @select="(k) => onAction(k, row)" />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog
    v-model="dialog.visible"
    :title="dialog.id ? t('project.closure.edit') : t('project.closure.create')"
    width="var(--bs-layout-dialog-md)"
    append-to-body
  >
    <el-alert :title="t('project.closure.submitTip')" type="info" :closable="false" class="closure-hint" />

    <el-form :model="form" label-width="110px">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="t('project.closure.projectId')">
            <ProjectSelect
              v-model="form.projectId"
              :placeholder="t('project.closure.selectProject')"
              :disabled="!!dialog.id"
              @change="loadGates"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.closure.closeDate')">
            <el-date-picker v-model="form.closeDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.closure.finalRevision')">
            <el-input v-model="form.finalRevision" maxlength="32" />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('project.closure.archiveList')">
            <el-input v-model="form.archiveList" type="textarea" :rows="3" maxlength="2000" />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('common.form.remark')">
            <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="500" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>

    <div v-if="form.projectId" v-loading="gatesLoading" class="closure-gates">
      <div class="closure-gates-title">{{ t('project.closure.gates.title') }}</div>
      <div v-for="gate in gates" :key="gate.code" class="closure-gate">
        <el-tag size="small" effect="light" round :type="gate.passed ? 'success' : 'danger'">
          {{ gate.passed ? t('project.closure.gates.passed') : t('project.closure.gates.blocked') }}
        </el-tag>
        <span class="closure-gate-label">{{ gate.label }}</span>
        <span class="closure-gate-detail">{{ gate.detail }}</span>
      </div>
      <el-empty v-if="!gates.length && !gatesLoading" :description="t('project.closure.gates.hint')" :image-size="40" />
    </div>

    <template #footer>
      <el-button @click="dialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button :loading="dialog.loading" :disabled="dialog.submitting" @click="save(false)">
        {{ t('common.action.saveDraft') }}
      </el-button>
      <el-button
        v-if="canSubmit"
        v-permission="'project:closure:submit'"
        type="primary"
        :loading="dialog.submitting"
        :disabled="dialog.loading"
        @click="save(true)"
      >
        {{ t('common.action.submitApproval') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.closure-hint {
  margin-bottom: var(--bs-space-3);
}

.closure-gates {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  padding: var(--bs-space-2) var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.closure-gates-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.closure-gate {
  display: flex;
  align-items: baseline;
  gap: var(--bs-space-2);
}

.closure-gate-label {
  flex: none;
  color: var(--bs-color-fg-default);
}

.closure-gate-detail {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
