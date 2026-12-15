<script setup lang="ts">
/**
 * 测量不确定度评定（0.45.0 B1b）。
 *
 * A/B 类分量：`u_i = |值/除数| × 灵敏系数`；`u_c = sqrt(Σu_i²)`；`U = u_c × k`；
 * 相对不确定度 = `U / 测量结果 × 100%`。前端只做实时预览，**以服务端计算为准**。
 */
import { computed, reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import { useListPage } from '@/composables/useListPage'
import { useIsMobile } from '@/composables/useIsMobile'
import {
  createUncertainty,
  deleteUncertainty,
  getInstrumentOptions,
  getUncertainty,
  listUncertainties,
  uncertaintyTransition,
  updateUncertainty,
} from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { UncertaintyComponentRow, UncertaintyRow } from '@/api/types'

defineOptions({ name: 'MetrologyUncertaintyList' })

const NS = 'asset.metrologyUncertainty'
const { t } = useI18n()
const { isMobile } = useIsMobile()

const columns: ListColumn[] = [
  { prop: 'recordNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'instrumentNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'instrumentName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'parameter', minWidth: 140, showOverflowTooltip: true },
  { prop: 'measuredValue', width: 130 },
  { prop: 'uc', width: 110 },
  { prop: 'expandedU', width: 110 },
  { prop: 'relativeU', width: 110, slot: 'relative' },
  { prop: 'evalDate', width: 115 },
  { prop: 'status', width: 100, slot: 'status' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: `${NS}.searchLabel`, placeholderKey: `${NS}.searchPlaceholder`, width: 240 },
  {
    key: 'status',
    labelKey: `${NS}.field.status`,
    type: 'select',
    options: [
      { value: 'draft', label: t(`${NS}.status.draft`) },
      { value: 'reviewing', label: t(`${NS}.status.reviewing`) },
      { value: 'effective', label: t(`${NS}.status.effective`) },
      { value: 'void', label: t(`${NS}.status.void`) },
    ],
    width: 130,
  },
])

const searchModel = ref<Record<string, unknown>>({ q: '' })

const list = useListPage<UncertaintyRow>({
  fetch: (params) => listUncertainties(params),
  defaultStatus: 'all',
})
const { loading, items, pagination } = list

function onSearch() {
  const filters: Record<string, unknown> = {}
  if (searchModel.value.status) filters.status = searchModel.value.status
  list.query.q = String(searchModel.value.q || '')
  list.query.filters = filters
  void list.search()
}

function onReset() {
  searchModel.value = { q: '' }
  list.query.filters = {}
  list.query.q = ''
  void list.reset()
}

function fetchInstruments(q: string) {
  return getInstrumentOptions(q).then((data) =>
    (data.items ?? []).map((i) => ({ id: i.code, label: `${i.code} · ${i.name}`, sub: i.statusText })),
  )
}

/* ---------------- 新建 / 编辑 ---------------- */

interface UncertaintyForm {
  instrumentNo: string
  parameter: string
  method: string
  measureRange: string
  measuredValue: string
  unit: string
  coverageFactor: number
  confidence: string
  evalDate: string
  evaluator: string
  reviewer: string
  remark: string
}

const dialog = reactive({ visible: false, saving: false, id: 0 })
const form = reactive<UncertaintyForm>({
  instrumentNo: '',
  parameter: '',
  method: '',
  measureRange: '',
  measuredValue: '',
  unit: '',
  coverageFactor: 2,
  confidence: '95%',
  evalDate: '',
  evaluator: '',
  reviewer: '',
  remark: '',
})
const components = ref<UncertaintyComponentRow[]>([])

function newComponent(): UncertaintyComponentRow {
  return {
    name: '',
    source: '',
    type: 'B',
    distribution: 'rect',
    compValue: 0,
    divisor: 1,
    sensitivity: 1,
  }
}

function resetForm() {
  Object.assign(form, {
    instrumentNo: '',
    parameter: '',
    method: '',
    measureRange: '',
    measuredValue: '',
    unit: '',
    coverageFactor: 2,
    confidence: '95%',
    evalDate: '',
    evaluator: '',
    reviewer: '',
    remark: '',
  })
  components.value = [newComponent()]
}

function openCreate() {
  resetForm()
  dialog.id = 0
  dialog.visible = true
}

async function openEdit(row: UncertaintyRow) {
  resetForm()
  dialog.id = row.id
  try {
    const detail = await getUncertainty(row.id)
    Object.assign(form, {
      instrumentNo: detail.instrumentNo,
      parameter: detail.parameter,
      method: detail.method,
      measureRange: detail.measureRange,
      measuredValue: detail.measuredValue,
      unit: detail.unit,
      coverageFactor: detail.coverageFactor,
      confidence: detail.confidence,
      evalDate: detail.evalDate,
      evaluator: detail.evaluator,
      reviewer: detail.reviewer,
      remark: detail.remark,
    })
    components.value = (detail.components ?? []).map((c) => ({ ...c }))
    if (!components.value.length) components.value = [newComponent()]
    dialog.visible = true
  } catch {
    /* http 已提示 */
  }
}

const preview = computed(() => {
  let totalSq = 0
  const values = components.value.map((c) => {
    const divisor = Number(c.divisor) > 0 ? Number(c.divisor) : 1
    const u = Math.abs(Number(c.compValue) || 0) / divisor * Math.abs(Number(c.sensitivity) || 1)
    totalSq += u * u
    return u
  })
  const uc = Math.sqrt(totalSq)
  const k = Number(form.coverageFactor) || 2
  const expanded = uc * k
  let relative: number | null = null
  const measured = Number(String(form.measuredValue || '').trim())
  if (measured) relative = Math.abs(expanded / measured) * 100
  return { uc, expanded, relative, values }
})

async function save() {
  if (!form.instrumentNo || !form.parameter) {
    ElMessage.warning(t(`${NS}.required`))
    return
  }
  if (!components.value.length) {
    ElMessage.warning(t(`${NS}.requiredComponent`))
    return
  }
  dialog.saving = true
  try {
    const payload = { ...form, components: components.value } as Record<string, unknown>
    if (dialog.id) {
      await updateUncertainty(dialog.id, payload)
    } else {
      await createUncertainty(payload)
    }
    ElMessage.success(t('common.message.saveSuccess'))
    dialog.visible = false
    await list.refresh()
  } catch {
    /* http 已提示 */
  } finally {
    dialog.saving = false
  }
}

/* ---------------- 行动作 ---------------- */

function rowActions(row: UncertaintyRow): ActionItem[] {
  const acts: ActionItem[] = [
    { key: 'edit', tip: 'common.action.edit', icon: 'Edit', perm: 'asset:metrologyUncertainty:edit' },
  ]
  if (row.status === 'draft') {
    acts.push({ key: 'submit', tip: `${NS}.action.submit`, icon: 'Promotion', perm: 'asset:metrologyUncertainty:edit' })
  }
  if (row.status === 'reviewing') {
    acts.push({ key: 'approve', tip: `${NS}.action.approve`, icon: 'CircleCheck', perm: 'asset:metrologyUncertainty:edit' })
    acts.push({ key: 'withdraw', tip: `${NS}.action.withdraw`, icon: 'RefreshLeft', perm: 'asset:metrologyUncertainty:edit' })
  }
  if (row.status === 'void') {
    acts.push({ key: 'restore', tip: `${NS}.action.restore`, icon: 'RefreshLeft', perm: 'asset:metrologyUncertainty:edit' })
  }
  acts.push({ key: 'delete', tip: 'common.action.delete', icon: 'Delete', danger: true, perm: 'asset:metrologyUncertainty:delete' , dangerRequest: () => ({ title: pickTitle(row), remove: () => deleteUncertainty(row.id), onDone: async () => { await list.refresh(); }, }) })
  return acts
}

async function onRowAction(key: string, row: UncertaintyRow) {
  if (key === 'edit') return openEdit(row)
  if (key === 'delete') {
    await ElMessageBox.confirm(t(`${NS}.deleteConfirm`), t('common.action.delete'), { type: 'warning' })
    await deleteUncertainty(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    await list.refresh()
    return
  }
  await uncertaintyTransition(row.id, key)
  ElMessage.success(t('common.message.saveSuccess'))
  await list.refresh()
}
</script>

<template>
  <ListPage :title="t(`${NS}.title`)" :loading="loading">
    <template #actions>
      <el-button v-permission="'asset:metrologyUncertainty:create'" type="primary" @click="openCreate">
        {{ t(`${NS}.create`) }}
      </el-button>
    </template>
    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="onSearch" @reset="onReset" />
    </template>
    <template #table>
      <ListTable
        :columns="columns"
        :data="items"
        :loading="loading"
        :total="pagination.total"
        :page="pagination.page"
        :size="pagination.size"
        row-key="id"
        @update:page="list.setPage"
        @update:size="list.setSize"
      >
        <template #relative="{ row }">
          {{ row.relativeU === null || row.relativeU === undefined ? '-' : `${row.relativeU}%` }}
        </template>
        <template #status="{ row }">
          <el-tag size="small" :type="row.status === 'effective' ? 'success' : row.status === 'void' ? 'danger' : row.status === 'reviewing' ? 'warning' : 'info'">
            {{ t(`${NS}.status.${row.status}`) }}
          </el-tag>
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="130" fixed="right">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" @select="(k: string) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
        <template #cardFooter="{ row }">
          <ActionBar :actions="rowActions(row)" @select="(k: string) => onRowAction(k, row)" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog v-model="dialog.visible" :title="dialog.id ? t(`${NS}.edit`) : t(`${NS}.create`)" width="var(--bs-layout-dialog-lg)" append-to-body>
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '120px'">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="t(`${NS}.field.instrument_no`)" required>
            <RemoteSelect v-model="form.instrumentNo" :fetch="fetchInstruments" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t(`${NS}.field.parameter`)" required>
            <el-input v-model="form.parameter" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.measure_range`)">
            <el-input v-model="form.measureRange" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.measured_value`)">
            <el-input v-model="form.measuredValue" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.unit`)">
            <el-input v-model="form.unit" :maxlength="20" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.coverage_factor`)">
            <el-input-number v-model="form.coverageFactor" :min="1" :max="10" :step="0.5" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.confidence`)">
            <el-input v-model="form.confidence" :maxlength="20" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.eval_date`)">
            <el-date-picker v-model="form.evalDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.evaluator`)">
            <el-input v-model="form.evaluator" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.reviewer`)">
            <el-input v-model="form.reviewer" :maxlength="64" />
          </el-form-item>
        </el-col>
      </el-row>

      <div class="unc-components">
        <div class="unc-components-head">
          <strong>{{ t(`${NS}.components`) }}</strong>
          <el-button size="small" @click="components.push(newComponent())">{{ t(`${NS}.addComponent`) }}</el-button>
        </div>
        <el-table :data="components" size="small" border>
          <el-table-column :label="t(`${NS}.field.comp_name`)" min-width="140">
            <template #default="{ row }"><el-input v-model="row.name" size="small" /></template>
          </el-table-column>
          <el-table-column :label="t(`${NS}.field.comp_type`)" width="90">
            <template #default="{ row }">
              <el-select v-model="row.type" size="small">
                <el-option label="A" value="A" />
                <el-option label="B" value="B" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column :label="t(`${NS}.field.comp_value`)" width="110">
            <template #default="{ row }"><el-input-number v-model="row.compValue" size="small" :controls="false" /></template>
          </el-table-column>
          <el-table-column :label="t(`${NS}.field.divisor`)" width="110">
            <template #default="{ row }"><el-input-number v-model="row.divisor" size="small" :controls="false" /></template>
          </el-table-column>
          <el-table-column :label="t(`${NS}.field.sensitivity`)" width="110">
            <template #default="{ row }"><el-input-number v-model="row.sensitivity" size="small" :controls="false" /></template>
          </el-table-column>
          <el-table-column :label="t(`${NS}.field.std_u`)" width="100">
            <template #default="{ $index }">{{ preview.values[$index]?.toFixed(4) }}</template>
          </el-table-column>
          <el-table-column width="70">
            <template #default="{ $index }">
              <el-button link type="danger" size="small" @click="components.splice($index, 1)">
                {{ t('common.action.delete') }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>
        <div class="unc-preview">
          <span>u_c = {{ preview.uc.toFixed(4) }}</span>
          <span>U = {{ preview.expanded.toFixed(4) }}</span>
          <span>U_rel = {{ preview.relative === null ? '-' : preview.relative.toFixed(2) + '%' }}</span>
        </div>
      </div>
    </el-form>
    <template #footer>
      <el-button @click="dialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="dialog.saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.unc-components {
  margin-top: 8px;
}
.unc-components-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.unc-preview {
  display: flex;
  gap: 18px;
  margin-top: 10px;
  font-weight: 600;
}
</style>
