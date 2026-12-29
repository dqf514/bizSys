<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import UserSelect from '@/components/form/UserSelect.vue'
import { useListPage } from '@/composables/useListPage'
import {
  applyTrainingAuthorization,
  confirmTrainingRecord,
  createTrainingRecord,
  listTrainingCourses,
  listTrainingRecords,
  trainingRecordCounts,
  updateTrainingRecord,
} from '@/api/hrTraining'

defineOptions({ name: 'TrainingRecordList' })

const { t } = useI18n()
const router = useRouter()
const NS = 'hr.training.record'

const searchModel = ref<Record<string, unknown>>({ q: '' })
const searchFields = computed<SearchField[]>(() => [{ key: 'q', labelKey: `${NS}.searchLabel`, width: 240 }])

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'draft', labelKey: `${NS}.status.draft`, count: 0 },
  { value: 'confirmed', labelKey: `${NS}.status.confirmed`, count: 0 },
])

const list = useListPage<Record<string, unknown>>({
  fetch: async (params) => {
    const d = await listTrainingRecords(params)
    return { items: d.items ?? [], total: d.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => void loadCounts(),
})

async function loadCounts() {
  await list.loadCounts(trainingRecordCounts, statusTabs.value)
}

function applySearch() {
  list.query.q = String(searchModel.value.q || '')
  list.search()
}

const columns: ListColumn[] = [
  { prop: 'recordNo', labelKey: `${NS}.recordNo`, width: 150 },
  { prop: 'userName', labelKey: `${NS}.userName`, width: 110 },
  { prop: 'courseTitle', labelKey: `${NS}.courseTitle`, minWidth: 190, showOverflowTooltip: true },
  { prop: 'examScore', labelKey: `${NS}.examScore`, width: 100 },
  { prop: 'result', labelKey: `${NS}.result`, width: 105, slot: 'result' },
  { prop: 'expireDate', labelKey: `${NS}.expireDate`, width: 120 },
  { prop: 'status', labelKey: 'common.form.status', width: 105, slot: 'status' },
  { prop: 'authId', labelKey: `${NS}.authId`, width: 110 },
]

const courseOpts = ref<{ label: string; value: number }[]>([])
async function loadCourses() {
  try {
    const d = await listTrainingCourses({ page: 1, size: 200, status: 'enabled' })
    courseOpts.value = d.items.map((c) => ({ label: `${c.courseNo} ${c.title}`, value: Number(c.id) }))
  } catch {
    courseOpts.value = []
  }
}

const createDlg = reactive({ visible: false, saving: false })
const createForm = reactive({
  courseId: undefined as number | undefined,
  userId: null as number | null,
  trainDate: '',
  examScore: undefined as number | undefined,
  result: 'pending',
  certNo: '',
  remark: '',
})

function openCreate() {
  Object.assign(createForm, {
    courseId: undefined,
    userId: null,
    trainDate: '',
    examScore: undefined,
    result: 'pending',
    certNo: '',
    remark: '',
  })
  void loadCourses()
  createDlg.visible = true
}

async function submitCreate() {
  if (!createForm.courseId || !createForm.userId) {
    ElMessage.warning(t(`${NS}.pickCourseUserTip`))
    return
  }
  createDlg.saving = true
  try {
    await createTrainingRecord({ ...createForm })
    ElMessage.success(t('common.message.createSuccess'))
    createDlg.visible = false
    list.refresh()
  } catch {
    /* http notified */
  } finally {
    createDlg.saving = false
  }
}

/* 草稿编辑弹窗 */
const editDlg = reactive({ visible: false, id: 0, examScore: undefined as number | undefined, result: 'pending', certNo: '', remark: '' })
function openEdit(row: Record<string, unknown>) {
  editDlg.id = Number(row.id)
  editDlg.examScore = row.examScore !== null && row.examScore !== undefined ? Number(row.examScore) : undefined
  editDlg.result = String(row.result || 'pending')
  editDlg.certNo = String(row.certNo || '')
  editDlg.remark = String(row.remark || '')
  editDlg.visible = true
}

async function submitEdit() {
  try {
    await updateTrainingRecord(editDlg.id, {
      examScore: editDlg.examScore,
      result: editDlg.result,
      certNo: editDlg.certNo,
      remark: editDlg.remark,
    })
    ElMessage.success(t('common.message.saveSuccess'))
    editDlg.visible = false
    list.refresh()
  } catch {
    /* http notified */
  }
}

async function onConfirm(row: Record<string, unknown>) {
  try {
    await ElMessageBox.confirm(t(`${NS}.confirmTip`), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await confirmTrainingRecord(Number(row.id))
    ElMessage.success(t('common.message.operationSuccess'))
    list.refresh()
  } catch {
    /* http notified */
  }
}

async function onApplyAuth(row: Record<string, unknown>) {
  try {
    const res = await applyTrainingAuthorization(Number(row.id))
    ElMessage.success(t(`${NS}.authDraftCreated`, { no: res.authNo }))
    list.refresh()
    try {
      await ElMessageBox.confirm(
        t(`${NS}.goAuthTip`, { no: res.authNo }),
        t(`${NS}.authDraftTitle`),
        { confirmButtonText: t(`${NS}.goAuthBtn`), cancelButtonText: t('common.action.cancel'), type: 'info' },
      )
      router.push('/hr/authorizations')
    } catch {
      /* stay on page */
    }
  } catch {
    /* http notified */
  }
}

function rowActions(row: Record<string, unknown>): ActionItem[] {
  const acts: ActionItem[] = []
  if (row.status === 'draft') {
    acts.push({ key: 'edit', tip: 'common.action.edit', icon: 'EditPen', perm: 'hr:trainingRecord:edit' })
    acts.push({ key: 'confirm', tip: `${NS}.confirmBtn`, icon: 'CircleCheck', perm: 'hr:trainingRecord:confirm' })
  }
  if (row.status === 'confirmed' && row.result === 'pass' && row.authType) {
    acts.push({
      key: 'auth',
      tip: row.authId ? `${NS}.viewAuthDraft` : `${NS}.applyAuth`,
      icon: 'Key',
      perm: 'hr:trainingRecord:auth',
    })
  }
  return acts
}

function onAction(k: string, row: Record<string, unknown>) {
  if (k === 'edit') openEdit(row)
  else if (k === 'confirm') void onConfirm(row)
  else if (k === 'auth') void onApplyAuth(row)
}
</script>

<template>
  <ListPage :title="t(`${NS}.pageTitle`)" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'hr:trainingRecord:create'" type="primary" size="small" @click="openCreate">
        {{ t(`${NS}.create`) }}
      </el-button>
    </template>
    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="applySearch" @reset="searchModel = { q: '' }; list.reset()" />
    </template>
    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="String(list.query.status)" @update:model-value="list.setStatus" />
    </template>
    <template #table>
      <ListTable :columns="columns" :data="list.items.value" :loading="list.loading.value" :total="list.total.value" :page="Number(list.query.page)" :size="Number(list.query.size)" row-key="id" @update:page="list.setPage" @update:size="list.setSize">
        <template #result="{ row }">
          <el-tag size="small" :type="row.result === 'pass' ? 'success' : row.result === 'fail' ? 'danger' : 'info'">
            {{ t(`${NS}.resultMap.${row.result}`) }}
          </el-tag>
        </template>
        <template #status="{ row }">
          <el-tag size="small" effect="plain">{{ t(`${NS}.status.${row.status}`) }}</el-tag>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="230" fixed="right">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k: string) => onAction(k, row)" />
            </template>
          </el-table-column>
        </template>
        <template #cardFooter="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(k: string) => onAction(k, row)" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog v-model="createDlg.visible" :title="t(`${NS}.create`)" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.courseTitle`)" required>
        <el-select v-model="createForm.courseId" filterable style="width: 100%">
          <el-option v-for="o in courseOpts" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.userName`)" required>
        <UserSelect v-model="createForm.userId" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.trainDate`)">
        <el-date-picker v-model="createForm.trainDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.examScore`)">
        <el-input-number v-model="createForm.examScore" :min="0" :max="100" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.result`)">
        <el-select v-model="createForm.result" style="width: 100%">
          <el-option v-for="r in ['pending', 'pass', 'fail', 'absent']" :key="r" :label="t(`${NS}.resultMap.${r}`)" :value="r" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.certNo`)"><el-input v-model="createForm.certNo" maxlength="64" /></el-form-item>
      <el-form-item :label="t(`${NS}.remark`)" ><el-input v-model="createForm.remark" type="textarea" :rows="2" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="createDlg.saving" @click="submitCreate">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="editDlg.visible" :title="t('common.action.edit')" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.examScore`)">
        <el-input-number v-model="editDlg.examScore" :min="0" :max="100" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.result`)">
        <el-select v-model="editDlg.result" style="width: 100%">
          <el-option v-for="r in ['pending', 'pass', 'fail', 'absent']" :key="r" :label="t(`${NS}.resultMap.${r}`)" :value="r" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.certNo`)"><el-input v-model="editDlg.certNo" maxlength="64" /></el-form-item>
      <el-form-item :label="t(`${NS}.remark`)"><el-input v-model="editDlg.remark" type="textarea" :rows="2" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="editDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="submitEdit">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>
</template>
