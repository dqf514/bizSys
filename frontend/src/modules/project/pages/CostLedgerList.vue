<script setup lang="ts">
/**
 * 项目成本归集台账（模型中心 0.35.0）。
 *
 * 口径（后端强约束，前端只负责不让人点空按钮）：
 * - 本页**只写人工行**（`source_type='manual'`）；报价基线 / 工时 / 工单 / 外协行由各自归集链路写，
 *   改删一律被服务端拒绝（99117）—— `editable=false` 的行不渲染编辑 / 删除。
 * - 成本**永不与结算单合并**：成本是内部口径，结算单是对客户口径。
 * - 选中项目后展示该项目的成本汇总（基线 / 实际 / 合计 + 按类型）。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import ProjectSelect from '../components/ProjectSelect.vue'
import { useListPage } from '@/composables/useListPage'
import { useRowBusy } from '@/composables/useRowBusy'
import { useDictOptions } from '@/composables/useDict'
import {
  costSummary,
  createCost,
  deleteCost,
  exportCosts,
  listCosts,
  priceCost,
  updateCost,
} from '@/api/project'
import type { CostType, ProjectCostLedger, ProjectCostSummary } from '@/api/types'

defineOptions({ name: 'CostLedgerList' })

const { t } = useI18n()
const busy = useRowBusy()
const costTypeDict = useDictOptions('mc_cost_type')
const sourceTypeDict = useDictOptions('mc_cost_source')

const searchModel = ref<Record<string, unknown>>({ q: '', costType: '', sourceType: '', period: '' })
const keyword = () => String(searchModel.value.q ?? '') || undefined
const str = (key: string) => String(searchModel.value[key] ?? '') || undefined
const projectId = ref<number | null>(null)

function currentFilters() {
  return {
    project_id: projectId.value ?? undefined,
    cost_type: str('costType'),
    source_type: str('sourceType'),
    period: str('period'),
  }
}

const searchFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'project.cost.searchLabel',
    placeholderKey: 'project.cost.searchPlaceholder',
    width: 240,
  },
  { key: 'costType', labelKey: 'project.cost.costType', type: 'select', options: costTypeDict.opts.value, width: 140 },
  {
    key: 'sourceType',
    labelKey: 'project.cost.sourceType',
    type: 'select',
    options: sourceTypeDict.opts.value,
    width: 140,
  },
  { key: 'period', labelKey: 'project.cost.period', type: 'month', width: 150 },
])

const list = useListPage<ProjectCostLedger>({
  fetch: async (params) => {
    const data = await listCosts({ ...params, q: keyword(), filters: currentFilters() })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  exportFn: (params) => exportCosts({ ...params, q: keyword(), filters: currentFilters() }),
  // 成本台账没有状态列：不下发 `status`
  defaultStatus: '',
})

const columns: ListColumn[] = [
  { prop: 'projectNo', labelKey: 'project.projectNo', width: 150 },
  { prop: 'wbsCode', labelKey: 'project.cost.wbsCode', width: 110 },
  { prop: 'costTypeText', labelKey: 'project.cost.costType', width: 100, sortable: 'cost_type' },
  { prop: 'amount', labelKey: 'project.cost.amount', width: 130, align: 'right', sortable: 'amount' },
  { prop: 'period', labelKey: 'project.cost.period', width: 100, sortable: 'period' },
  { prop: 'sourceTypeText', labelKey: 'project.cost.sourceType', width: 110, sortable: 'source_type' },
  { prop: 'sourceNo', labelKey: 'project.cost.sourceNo', width: 160 },
  { prop: 'note', labelKey: 'project.cost.note', minWidth: 180 },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 160, sortable: 'create_time' },
]

function costTypeLabel(row: ProjectCostLedger): string {
  return costTypeDict.opts.value.find((o) => o.value === row.costType)?.label ?? (row.costTypeText || row.costType)
}

function sourceTypeLabel(row: ProjectCostLedger): string {
  return sourceTypeDict.opts.value.find((o) => o.value === row.sourceType)?.label ?? (row.sourceTypeText || row.sourceType)
}

/* ---------------- 项目成本汇总 ---------------- */

const summary = ref<ProjectCostSummary | null>(null)
const summaryLoading = ref(false)

async function loadSummary() {
  if (!projectId.value) {
    summary.value = null
    return
  }
  summaryLoading.value = true
  try {
    summary.value = await costSummary(projectId.value)
  } catch {
    summary.value = null
  } finally {
    summaryLoading.value = false
  }
}

function onProjectChange() {
  void loadSummary()
  list.search()
}

/** 汇总里的类型码 → 字典标签（没加载时回落码本身） */
function typeLabel(code: string): string {
  return costTypeDict.opts.value.find((o) => o.value === code)?.label ?? code
}

/* ---------------- 新建 / 编辑（仅人工行）---------------- */

const dialog = reactive({ visible: false, loading: false, id: 0 })
const form = reactive({
  projectId: null as number | null,
  wbsCode: '',
  costType: 'labor' as CostType,
  amount: 0,
  period: '',
  sourceNo: '',
  note: '',
  version: undefined as number | undefined,
})

function openCreate() {
  dialog.id = 0
  form.projectId = projectId.value
  form.wbsCode = ''
  form.costType = 'labor'
  form.amount = 0
  form.period = ''
  form.sourceNo = ''
  form.note = ''
  form.version = undefined
  dialog.visible = true
}

function openEdit(row: ProjectCostLedger) {
  dialog.id = row.id
  form.projectId = row.projectId
  form.wbsCode = row.wbsCode
  form.costType = row.costType
  form.amount = row.amount
  form.period = row.period
  form.sourceNo = row.sourceNo
  form.note = row.note
  form.version = row.version
  dialog.visible = true
}

async function save() {
  if (!form.projectId) {
    ElMessage.warning(t('project.cost.projectRequired'))
    return
  }
  if (!form.costType) {
    ElMessage.warning(t('project.cost.costTypeRequired'))
    return
  }
  if (!(form.amount > 0)) {
    ElMessage.warning(t('project.cost.amountRequired'))
    return
  }
  dialog.loading = true
  const payload = {
    projectId: form.projectId,
    wbsCode: form.wbsCode,
    costType: form.costType,
    amount: form.amount,
    period: form.period,
    sourceNo: form.sourceNo,
    note: form.note,
    version: form.version,
  }
  try {
    if (dialog.id) {
      await updateCost(dialog.id, payload)
    } else {
      await createCost(payload)
    }
    ElMessage.success(t('common.message.saveSuccess'))
    dialog.visible = false
    list.refresh()
    void loadSummary()
  } catch {
    /* http notifies */
  } finally {
    dialog.loading = false
  }
}

function costActions(row: ProjectCostLedger): ActionItem[] {
  if (!row.editable) {
    // 工单完工自动生成的成本行金额恒 0（待核价）——给一条专用核价通道（FB202612160007）；
    // 报价基线 / 工时 / 外协行仍保持只读（99117 口径不变）。
    if (row.sourceType === 'work_order') {
      return [{ key: 'price', tip: 'project.cost.price', perm: 'project:cost:edit' }]
    }
    return []
  }
  return [
    { key: 'edit', tip: 'common.action.edit', perm: 'project:cost:edit' },
    {
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'project:cost:delete',
      danger: true,
      dangerRequest: () => ({
        title: row.sourceNo || row.costTypeText || String(row.id),
        remove: () => deleteCost(row.id),
        onDone: async () => {
          await list.refresh()
          await loadSummary()
        },
      }),
    },
  ]
}

/* ---------------- 工单成本行核价 ---------------- */

const priceDialog = reactive({
  visible: false,
  loading: false,
  id: 0,
  version: 0,
  sourceNo: '',
  amount: 0,
  note: '',
})

function openPrice(row: ProjectCostLedger) {
  priceDialog.id = row.id
  priceDialog.version = row.version
  priceDialog.sourceNo = row.sourceNo || row.costTypeText || String(row.id)
  priceDialog.amount = Number(row.amount) || 0
  priceDialog.note = ''
  priceDialog.visible = true
}

async function submitPrice() {
  if (!(Number(priceDialog.amount) >= 0)) {
    ElMessage.warning(t('project.cost.priceAmountHint'))
    return
  }
  priceDialog.loading = true
  try {
    await priceCost(priceDialog.id, {
      amount: Number(priceDialog.amount),
      note: priceDialog.note.trim() || undefined,
      version: priceDialog.version,
    })
    ElMessage.success(t('project.cost.priceSuccess'))
    priceDialog.visible = false
    list.refresh()
    void loadSummary()
  } catch {
    /* http notifies */
  } finally {
    priceDialog.loading = false
  }
}

async function onAction(key: string, row: ProjectCostLedger) {
  if (key === 'edit') {
    openEdit(row)
    return
  }
  if (key === 'price') {
    openPrice(row)
    return
  }
  if (key === 'delete') {
    try {
      await busy.run(row.id, async () => {
        await deleteCost(row.id)
        ElMessage.success(t('common.message.deleteSuccess'))
        list.refresh()
        void loadSummary()
      })
    } catch {
      /* http notifies */
    }
  }
}

function onReset() {
  searchModel.value = { q: '', costType: '', sourceType: '', period: '' }
  projectId.value = null
  summary.value = null
  list.reset()
}

onMounted(() => void loadSummary())
</script>

<template>
  <ListPage :title="t('project.cost.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'project:cost:create'" type="primary" size="small" @click="openCreate">
        {{ t('project.cost.create') }}
      </el-button>
      <ExportButton v-permission="'project:cost:export'" :export-fn="() => list.exportList()" />
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="list.search" @reset="onReset">
        <div class="cost-project">
          <span class="cost-project-label">{{ t('project.cost.projectId') }}</span>
          <ProjectSelect
            v-model="projectId"
            :placeholder="t('project.cost.selectProject')"
            @change="onProjectChange"
          />
        </div>
      </SearchBar>
    </template>

    <template #toolbar>
      <div v-if="summary" v-loading="summaryLoading" class="cost-summary">
        <span class="cost-summary-item">
          <span class="cost-summary-label">{{ t('project.cost.summary.baseline') }}</span>
          <span class="cost-summary-value">{{ summary.baseline }}</span>
        </span>
        <span class="cost-summary-item">
          <span class="cost-summary-label">{{ t('project.cost.summary.actual') }}</span>
          <span class="cost-summary-value">{{ summary.actual }}</span>
        </span>
        <span class="cost-summary-item">
          <span class="cost-summary-label">{{ t('project.cost.summary.variance') }}</span>
          <span
            class="cost-summary-value cost-summary-total"
            :class="{ 'cost-over': summary.variance > 0 }"
          >
            {{ summary.variance }}
          </span>
        </span>
        <span v-for="(value, code) in summary.actualByType" :key="code" class="cost-summary-item">
          <span class="cost-summary-label">{{ typeLabel(String(code)) }}</span>
          <span class="cost-summary-value">
            {{ value }} / {{ summary.baselineByType?.[code] ?? 0 }}
          </span>
        </span>
      </div>
      <el-alert
        v-else
        :title="t('project.cost.summary.hint')"
        type="info"
        :closable="false"
        class="cost-summary-hint"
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
        <template #costTypeText="{ row }">{{ costTypeLabel(row) }}</template>
        <template #sourceTypeText="{ row }">{{ sourceTypeLabel(row) }}</template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="90"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar v-if="costActions(row).length" :actions="costActions(row)" @select="(k) => onAction(k, row)" />
              <span v-else>-</span>
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog
    v-model="dialog.visible"
    :title="dialog.id ? t('project.cost.edit') : t('project.cost.create')"
    width="var(--bs-layout-dialog-md)"
    append-to-body
  >
    <el-alert :title="t('project.cost.readonlyHint')" type="info" :closable="false" class="cost-hint" />
    <el-form :model="form" label-width="110px">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="t('project.cost.projectId')">
            <ProjectSelect v-model="form.projectId" :placeholder="t('project.cost.selectProject')" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.cost.wbsCode')">
            <el-input v-model="form.wbsCode" maxlength="32" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.cost.costType')">
            <el-select v-model="form.costType" style="width: 100%">
              <el-option
                v-for="opt in costTypeDict.opts.value"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.cost.amount')">
            <el-input-number v-model="form.amount" :min="0" :precision="2" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.cost.period')">
            <el-date-picker v-model="form.period" type="month" value-format="YYYY-MM" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.cost.sourceNo')">
            <el-input v-model="form.sourceNo" maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('project.cost.note')">
            <el-input v-model="form.note" type="textarea" :rows="2" maxlength="500" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="dialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="dialog.loading" @click="save">
        {{ t('common.action.save') }}
      </el-button>
    </template>
  </el-dialog>

  <!-- 工单成本行核价（FB202612160007）：完工自动生成的 0 元行此前无修正入口 -->
  <el-dialog
    v-model="priceDialog.visible"
    :title="t('project.cost.priceTitle')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
  >
    <el-alert :title="t('project.cost.priceHint')" type="info" :closable="false" class="cost-hint" />
    <el-form label-width="110px">
      <el-form-item :label="t('project.cost.sourceNo')">
        <span>{{ priceDialog.sourceNo }}</span>
      </el-form-item>
      <el-form-item :label="t('project.cost.amount')">
        <el-input-number v-model="priceDialog.amount" :min="0" :precision="2" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t('project.cost.note')">
        <el-input
          v-model="priceDialog.note"
          type="textarea"
          :rows="2"
          maxlength="500"
          :placeholder="t('project.cost.priceNotePlaceholder')"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="priceDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="priceDialog.loading" @click="submitPrice">
        {{ t('project.cost.price') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.cost-project {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-top: var(--bs-space-2);
  max-width: var(--bs-layout-field-max-width);
}

.cost-project-label {
  flex: none;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.cost-summary {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--bs-space-4);
  width: 100%;
  padding: var(--bs-space-2) var(--bs-layout-content-padding);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.cost-summary-item {
  display: inline-flex;
  align-items: baseline;
  gap: var(--bs-space-1);
}

.cost-summary-label {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.cost-summary-value {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.cost-over {
  color: var(--bs-color-semantic-danger);
}

.cost-summary-total {
  color: var(--bs-color-brand-primary);
}

.cost-summary-hint,
.cost-hint {
  width: 100%;
  margin-bottom: var(--bs-space-2);
}
</style>
