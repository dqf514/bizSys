<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import { useListPage } from '@/composables/useListPage'
import {
  createTrainingCourse,
  deleteTrainingCourse,
  listTrainingCourses,
  updateTrainingCourse,
} from '@/api/hrTraining'

defineOptions({ name: 'TrainingCourseList' })

const { t } = useI18n()
const NS = 'hr.training.course'
const searchModel = ref<Record<string, unknown>>({ q: '' })
const searchFields: SearchField[] = [{ key: 'q', labelKey: `${NS}.searchLabel`, width: 240 }]

const columns: ListColumn[] = [
  { prop: 'courseNo', labelKey: `${NS}.courseNo`, width: 150 },
  { prop: 'title', labelKey: `${NS}.titleField`, minWidth: 200, showOverflowTooltip: true },
  { prop: 'category', labelKey: `${NS}.category`, width: 120 },
  { prop: 'stdCodes', labelKey: `${NS}.stdCodes`, minWidth: 160, showOverflowTooltip: true },
  { prop: 'authType', labelKey: `${NS}.authType`, width: 120 },
  { prop: 'hours', labelKey: `${NS}.hours`, width: 90 },
  { prop: 'passScore', labelKey: `${NS}.passScore`, width: 100 },
  { prop: 'validMonths', labelKey: `${NS}.validMonths`, width: 110 },
  { prop: 'status', labelKey: 'common.form.status', width: 100 },
]

const list = useListPage<Record<string, unknown>>({
  fetch: async (params) => {
    const d = await listTrainingCourses(params)
    return { items: d.items ?? [], total: d.total ?? 0 }
  },
  defaultStatus: 'all',
})

function applySearch() {
  list.query.q = String(searchModel.value.q || '')
  list.search()
}

const dlg = reactive({ visible: false, saving: false, editingId: 0 })
const form = reactive({
  title: '',
  category: 'method',
  stdCodes: '',
  authType: '',
  hours: undefined as number | undefined,
  validMonths: undefined as number | undefined,
  passScore: undefined as number | undefined,
  status: 'enabled',
  remark: '',
})

function openCreate() {
  dlg.editingId = 0
  Object.assign(form, {
    title: '',
    category: 'method',
    stdCodes: '',
    authType: '',
    hours: undefined,
    validMonths: undefined,
    passScore: undefined,
    status: 'enabled',
    remark: '',
  })
  dlg.visible = true
}

function openEdit(row: Record<string, unknown>) {
  dlg.editingId = Number(row.id)
  Object.assign(form, {
    title: String(row.title || ''),
    category: String(row.category || 'method'),
    stdCodes: String(row.stdCodes || ''),
    authType: String(row.authType || ''),
    hours: row.hours !== null && row.hours !== undefined ? Number(row.hours) : undefined,
    validMonths: row.validMonths !== null && row.validMonths !== undefined ? Number(row.validMonths) : undefined,
    passScore: row.passScore !== null && row.passScore !== undefined ? Number(row.passScore) : undefined,
    status: String(row.status || 'enabled'),
    remark: String(row.remark || ''),
  })
  dlg.visible = true
}

async function save() {
  if (!form.title.trim()) {
    ElMessage.warning(t(`${NS}.titleRequired`))
    return
  }
  dlg.saving = true
  try {
    if (dlg.editingId) await updateTrainingCourse(dlg.editingId, { ...form })
    else await createTrainingCourse({ ...form })
    ElMessage.success(t('common.message.saveSuccess'))
    dlg.visible = false
    list.refresh()
  } catch {
    /* http notified */
  } finally {
    dlg.saving = false
  }
}

function rowActions(row: Record<string, unknown>): ActionItem[] {
  return [
    { key: 'edit', tip: 'common.action.edit', icon: 'EditPen', perm: 'hr:trainingCourse:edit' },
    {
      key: 'delete',
      tip: 'common.action.delete',
      icon: 'Delete',
      perm: 'hr:trainingCourse:delete',
      dangerRequest: () => ({
        title: String(row.title || ''),
        remove: () => deleteTrainingCourse(Number(row.id)),
        onDone: async () => {
          await list.refresh()
        },
      }),
    },
  ]
}

async function onAction(k: string, row: Record<string, unknown>) {
  if (k === 'edit') openEdit(row)
}
</script>

<template>
  <ListPage :title="t(`${NS}.pageTitle`)" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'hr:trainingCourse:create'" type="primary" size="small" @click="openCreate">
        {{ t(`${NS}.create`) }}
      </el-button>
    </template>
    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="applySearch" @reset="searchModel = { q: '' }; list.reset()" />
    </template>
    <template #table>
      <ListTable :columns="columns" :data="list.items.value" :loading="list.loading.value" :total="list.total.value" :page="Number(list.query.page)" :size="Number(list.query.size)" row-key="id" @update:page="list.setPage" @update:size="list.setSize">
        <template #courseNo="{ row }">
          <el-button link type="primary" @click="openEdit(row)">{{ row.courseNo }}</el-button>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="140" fixed="right">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k: string) => onAction(k, row)" />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog v-model="dlg.visible" :title="dlg.editingId ? t('common.action.edit') : t(`${NS}.create`)" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.titleField`)" required><el-input v-model="form.title" maxlength="200" /></el-form-item>
      <el-form-item :label="t(`${NS}.category`)"><el-input v-model="form.category" maxlength="32" /></el-form-item>
      <el-form-item :label="t(`${NS}.stdCodes`)"><el-input v-model="form.stdCodes" maxlength="500" /></el-form-item>
      <el-form-item :label="t(`${NS}.authType`)">
        <el-select v-model="form.authType" clearable style="width: 100%">
          <el-option label="test_item" value="test_item" />
          <el-option label="device" value="device" />
          <el-option label="report_role" value="report_role" />
          <el-option label="signer" value="signer" />
        </el-select>
        <p class="tip">{{ t(`${NS}.authTypeTip`) }}</p>
      </el-form-item>
      <el-form-item :label="t(`${NS}.hours`)"><el-input-number v-model="form.hours" :min="0" style="width: 100%" /></el-form-item>
      <el-form-item :label="t(`${NS}.passScore`)"><el-input-number v-model="form.passScore" :min="0" :max="100" style="width: 100%" /></el-form-item>
      <el-form-item :label="t(`${NS}.validMonths`)"><el-input-number v-model="form.validMonths" :min="1" :max="120" :precision="0" style="width: 100%" /></el-form-item>
      <el-form-item :label="t('common.form.status')">
        <el-select v-model="form.status" style="width: 100%">
          <el-option label="enabled" value="enabled" />
          <el-option label="disabled" value="disabled" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.remark`)"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dlg.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="dlg.saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.tip {
  margin: 0;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
