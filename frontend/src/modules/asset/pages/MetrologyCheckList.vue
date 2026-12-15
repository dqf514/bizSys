<script setup lang="ts">
/**
 * 期间核查（0.45.0 B1b）。
 *
 * - 核查记录：自动判定 `|实测-参考|/SDR`（<=0.8 合格 / <=1 偏离 / >1 不合格），偏差必须闭环；
 * - 方法模板：周期 / SDR / 环境要求（Ledger 九件套）。
 */
import { computed, reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import ListTable from '@/components/list/ListTable.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import RemoteSelect from '@/components/form/RemoteSelect.vue'
import { useListPage } from '@/composables/useListPage'
import { useIsMobile } from '@/composables/useIsMobile'
import {
  checkRecordApi,
  checkTemplateApi,
  closeCheckRecord,
  getCheckTemplateOptions,
  getInstrumentOptions,
} from '@/api/metrology'
import type { ListColumn } from '@/components/list/types'
import type { CheckRecordRow } from '@/api/types'

defineOptions({ name: 'MetrologyCheckList' })

const NS = 'asset.metrologyCheck'
const { t } = useI18n()
const { isMobile } = useIsMobile()
const tab = ref<'record' | 'template'>('record')

const columns: ListColumn[] = [
  { prop: 'checkNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'instrumentNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'instrumentName', minWidth: 160, showOverflowTooltip: true },
  { prop: 'checkDate', width: 115 },
  { prop: 'nextDate', width: 115 },
  { prop: 'paramName', width: 110 },
  { prop: 'measuredValue', width: 100 },
  { prop: 'referenceValue', width: 100 },
  { prop: 'deviationRatio', width: 100, slot: 'ratio' },
  { prop: 'result', width: 100, slot: 'result' },
  { prop: 'deviationStatus', width: 110, slot: 'deviation' },
  { prop: 'status', width: 100, slot: 'status' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
]

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', label: t('common.action.all'), count: 0 },
  { value: 'pending', label: t(`${NS}.status.pending`), count: 0 },
  { value: 'processing', label: t(`${NS}.status.processing`), count: 0 },
  { value: 'closed', label: t(`${NS}.status.closed`), count: 0 },
])

const list = useListPage<CheckRecordRow>({
  fetch: async (params) => {
    const data = await checkRecordApi.list(params)
    void refreshCounts()
    return data
  },
  exportFn: (params) => checkRecordApi.exportList(params),
  defaultStatus: 'all',
})
const { loading, items, query, pagination } = list

async function refreshCounts() {
  await list.loadCounts(() => checkRecordApi.counts(), statusTabs.value)
}

function fetchInstruments(q: string) {
  return getInstrumentOptions(q).then((data) =>
    (data.items ?? []).map((i) => ({ id: i.code, label: `${i.code} · ${i.name}`, sub: i.statusText })),
  )
}

function fetchTemplates(q: string) {
  return getCheckTemplateOptions(q).then((data) =>
    (data.items ?? []).map((i) => ({
      id: String(i.code),
      label: String(i.name),
      sub: `${t(`${NS}.field.cycle_months`)} ${i.cycleMonths ?? '-'}`,
    })),
  )
}

/* ---------------- 新建记录 ---------------- */

const createDialog = reactive({ visible: false, saving: false })
const form = reactive<Record<string, string | number | undefined>>({
  instrumentNo: '',
  templateNo: '',
  checkDate: '',
  nextDate: '',
  judgeMode: 'auto',
  paramName: '',
  measuredValue: undefined,
  referenceValue: undefined,
  sdr: undefined,
  triggerType: 'manual',
  envTemp: undefined,
  envHumidity: undefined,
  envPressure: '',
  deviationDesc: '',
  remark: '',
})

function openCreate() {
  Object.assign(form, {
    instrumentNo: '',
    templateNo: '',
    checkDate: '',
    nextDate: '',
    judgeMode: 'auto',
    paramName: '',
    measuredValue: undefined,
    referenceValue: undefined,
    sdr: undefined,
    triggerType: 'manual',
    envTemp: undefined,
    envHumidity: undefined,
    envPressure: '',
    deviationDesc: '',
    remark: '',
  })
  createDialog.visible = true
}

async function saveCreate() {
  if (!form.instrumentNo) {
    ElMessage.warning(t(`${NS}.required`))
    return
  }
  createDialog.saving = true
  try {
    await checkRecordApi.create({ ...form })
    ElMessage.success(t('common.message.saveSuccess'))
    createDialog.visible = false
    await list.refresh()
    await refreshCounts()
  } catch {
    /* http 已提示 */
  } finally {
    createDialog.saving = false
  }
}

/* ---------------- 闭环 ---------------- */

const closeDialog = reactive({ visible: false, saving: false, id: 0, action: '', handler: '', conclusion: '' })

function openClose(row: CheckRecordRow) {
  closeDialog.id = row.id
  closeDialog.action = row.deviationAction || ''
  closeDialog.handler = row.handler || ''
  closeDialog.conclusion = ''
  closeDialog.visible = true
}

async function submitClose() {
  closeDialog.saving = true
  try {
    await closeCheckRecord(closeDialog.id, {
      action: closeDialog.action,
      handler: closeDialog.handler,
      conclusion: closeDialog.conclusion,
    })
    ElMessage.success(t('common.message.saveSuccess'))
    closeDialog.visible = false
    await list.refresh()
    await refreshCounts()
  } catch {
    /* http 已提示 */
  } finally {
    closeDialog.saving = false
  }
}

function rowActions(row: CheckRecordRow): ActionItem[] {
  const acts: ActionItem[] = []
  if (row.status !== 'closed') {
    acts.push({ key: 'close', tip: `${NS}.action.close`, icon: 'CircleCheck', perm: 'asset:metrologyCheck:close' })
  }
  acts.push({ key: 'delete', tip: 'common.action.delete', icon: 'Delete', danger: true, perm: 'asset:metrologyCheck:delete' , dangerRequest: () => ({ title: pickTitle(row), remove: () => checkRecordApi.remove(row.id), onDone: async () => { await list.refresh(); await refreshCounts(); }, }) })
  return acts
}

async function onRowAction(key: string, row: CheckRecordRow) {
  if (key === 'close') return openClose(row)
  if (key === 'delete') {
    await ElMessageBox.confirm(t(`${NS}.deleteConfirm`), t('common.action.delete'), { type: 'warning' })
    await checkRecordApi.remove(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    await list.refresh()
    await refreshCounts()
  }
}

const ratioClass = computed(() => (row: CheckRecordRow) => {
  const ratio = Number(row.deviationRatio ?? -1)
  if (ratio > 1) return 'mt-danger'
  if (ratio > 0.8) return 'mt-warn'
  return ''
})
</script>

<template>
  <div class="bs-page bs-page--fill">
    <el-tabs v-model="tab" class="check-tabs">
      <el-tab-pane :label="t(`${NS}.tabRecord`)" name="record">
        <div class="check-pane">
          <ListPage :title="t(`${NS}.title`)" :loading="loading">
            <template #actions>
              <el-button v-permission="'asset:metrologyCheck:create'" type="primary" @click="openCreate">
                {{ t(`${NS}.create`) }}
              </el-button>
              <el-button v-permission="'asset:metrologyCheck:export'" @click="list.exportList()">
                {{ t('common.action.export') }}
              </el-button>
            </template>
            <template #statusTabs>
              <StatusTabs :tabs="statusTabs" :model-value="String(query.status)" @update:model-value="list.setStatus" />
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
                <template #ratio="{ row }">
                  <span :class="ratioClass(row)">{{ row.deviationRatio ?? '-' }}</span>
                </template>
                <template #result="{ row }">
                  <el-tag size="small" :type="row.result === 'pass' ? 'success' : row.result === 'deviate' ? 'warning' : 'danger'">
                    {{ t(`${NS}.option.result.${row.result}`) }}
                  </el-tag>
                </template>
                <template #deviation="{ row }">
                  <el-tag size="small" :type="row.deviationStatus === 'closed' ? 'success' : row.deviationStatus === 'open' ? 'danger' : 'info'">
                    {{ t(`${NS}.deviation.${row.deviationStatus || 'none'}`) }}
                  </el-tag>
                </template>
                <template #status="{ row }">
                  <el-tag size="small" :type="row.status === 'closed' ? 'success' : row.status === 'processing' ? 'warning' : 'info'">
                    {{ t(`${NS}.status.${row.status}`) }}
                  </el-tag>
                </template>
                <template #extraColumns>
                  <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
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
        </div>
      </el-tab-pane>
      <el-tab-pane :label="t(`${NS}.tabTemplate`)" name="template">
        <LedgerPage
          :ns="NS"
          :api="checkTemplateApi"
          perm-prefix="asset:metrologyCheck"
          :columns="[
            { prop: 'templateNo', minWidth: 150 },
            { prop: 'name', minWidth: 180 },
            { prop: 'instrumentType', width: 110 },
            { prop: 'cycleMonths', width: 100 },
            { prop: 'sdr', width: 100 },
            { prop: 'envRequirement', minWidth: 180, showOverflowTooltip: true },
            { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
          ]"
          :locked-states="['disabled']"
          doc-no-prop="templateNo"
          :system-fields="['template_no']"
        />
      </el-tab-pane>
    </el-tabs>
  </div>

  <el-dialog v-model="createDialog.visible" :title="t(`${NS}.create`)" width="var(--bs-layout-dialog-lg)" append-to-body>
    <el-form :label-position="isMobile ? 'top' : 'right'" :label-width="isMobile ? undefined : '120px'">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="t(`${NS}.field.instrument_no`)" required>
            <RemoteSelect v-model="form.instrumentNo" :fetch="fetchInstruments" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t(`${NS}.field.template_no`)">
            <RemoteSelect v-model="form.templateNo" :fetch="fetchTemplates" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.check_date`)">
            <el-date-picker v-model="form.checkDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.next_date`)">
            <el-date-picker v-model="form.nextDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.judge_mode`)">
            <el-select v-model="form.judgeMode" style="width: 100%">
              <el-option :label="t(`${NS}.option.judge_mode.auto`)" value="auto" />
              <el-option :label="t(`${NS}.option.judge_mode.manual`)" value="manual" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.param_name`)">
            <el-input v-model="form.paramName" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.measured_value`)">
            <el-input-number v-model="form.measuredValue" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.reference_value`)">
            <el-input-number v-model="form.referenceValue" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.sdr`)">
            <el-input-number v-model="form.sdr" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.env_temp`)">
            <el-input-number v-model="form.envTemp" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t(`${NS}.field.env_humidity`)">
            <el-input-number v-model="form.envHumidity" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t(`${NS}.field.deviation_desc`)">
            <el-input v-model="form.deviationDesc" type="textarea" :rows="2" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="createDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="createDialog.saving" @click="saveCreate">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="closeDialog.visible" :title="t(`${NS}.action.close`)" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.field.deviation_action`)" required>
        <el-input v-model="closeDialog.action" type="textarea" :rows="2" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.handler`)">
        <el-input v-model="closeDialog.handler" :maxlength="64" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.field.conclusion`)">
        <el-input v-model="closeDialog.conclusion" :maxlength="255" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="closeDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="closeDialog.saving" @click="submitClose">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.check-tabs {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
.check-pane {
  flex: 1;
  min-height: 0;
}
.mt-danger {
  color: var(--bs-color-semantic-danger);
  font-weight: 600;
}
.mt-warn {
  color: var(--bs-color-semantic-warning);
  font-weight: 600;
}
</style>
