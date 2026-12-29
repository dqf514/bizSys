<script setup lang="ts">
/** 齐套检查（`mes_kitting`）：保留原台账与流转，并提供「齐套自动核算台」自动核算 + 人工确认解锁。 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { kittingApi } from '@/api/mes'
import {
  addKittingManualLine,
  confirmKitting,
  listKittingLines,
  recalcKitting,
  updateKittingContext,
  type KittingLineItem,
} from '@/api/mes'
import { listTasks } from '@/api/task'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'

defineOptions({ name: 'KittingList' })

const NS = 'mes.kitting'
const { t } = useI18n()

const columns: ListColumn[] = [
  { prop: 'kittingNo', minWidth: 150, showOverflowTooltip: true },
  { prop: 'planNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'checker', width: 110, showOverflowTooltip: true },
  { prop: 'checkDate', width: 120 },
  { prop: 'shortageList', minWidth: 200, showOverflowTooltip: true },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  { key: 'plan_no', labelKey: `${NS}.field.plan_no`, width: 180 },
  { key: 'checker', labelKey: `${NS}.field.checker`, width: 150 },
])

/* ---------------- 齐套自动核算台抽屉 ---------------- */
interface KitOption {
  id: number
  kittingNo: string
  projectNo: string
  planNo: string
  status: string
  taskId?: number | null
  manualNote?: string
}

const hubVisible = ref(false)
const hubLoading = ref(false)
const kitOptions = ref<KitOption[]>([])
const selectedKitId = ref<number | null>(null)
const currentKit = ref<KitOption | null>(null)
const lines = ref<KittingLineItem[]>([])
const taskIdInput = ref<number | null>(null)
const manualNoteInput = ref('')
const taskOpts = ref<{ id: number; label: string }[]>([])

async function loadTaskOptions(q: string) {
  try {
    const r = await listTasks({ page: 1, size: 20, q: q || undefined })
    taskOpts.value = (r.items || []).map((x) => ({ id: x.id, label: `${x.taskNo || x.id} · ${x.taskName}` }))
  } catch {
    taskOpts.value = []
  }
}

async function loadKitOptions() {
  const res = await kittingApi.list({ page: 1, size: 50 })
  const rows = (res.items || []) as unknown as KitOption[]
  kitOptions.value = rows
  const first = rows[0]
  if (!selectedKitId.value && first) {
    selectedKitId.value = first.id
  }
}

async function loadLinesAndContext() {
  if (!selectedKitId.value) return
  hubLoading.value = true
  try {
    const [ln, kit] = await Promise.all([
      listKittingLines(selectedKitId.value),
      kittingApi.detail(selectedKitId.value) as Promise<Record<string, unknown>>,
    ])
    lines.value = ln.items || []
    currentKit.value = kit as unknown as KitOption
    taskIdInput.value = (kit.taskId as number | null) ?? null
    manualNoteInput.value = (kit.manualNote as string) || ''
    if (!taskIdInput.value) await loadTaskOptions('')
    else {
      await loadTaskOptions('')
      const existingId = taskIdInput.value
      if (!taskOpts.value.some((o) => o.id === existingId)) {
        const tr = await listTasks({ page: 1, size: 50 })
        for (const it of tr.items || []) {
          if (it.id === existingId) {
            taskOpts.value.push({ id: it.id, label: `${it.taskNo || it.id} · ${it.taskName}` })
            break
          }
        }
      }
    }
  } catch {
    /* http notifies */
  } finally {
    hubLoading.value = false
  }
}

function openHub() {
  hubVisible.value = true
  void (async () => {
    try {
      await loadKitOptions()
      await loadLinesAndContext()
    } catch {
      /* http notifies */
    }
  })()
}

function onSelectKit() {
  void loadLinesAndContext()
}

async function doRecalc() {
  if (!selectedKitId.value) return
  hubLoading.value = true
  try {
    const r = await recalcKitting(selectedKitId.value)
    ElMessage.success(t('mes.kittingOps.recalcDone', { fail: r.result.fail, unknown: r.result.unknown }))
    await loadLinesAndContext()
  } catch {
    /* http notifies */
  } finally {
    hubLoading.value = false
  }
}

async function saveContext() {
  if (!selectedKitId.value) return
  try {
    await updateKittingContext(selectedKitId.value, { taskId: taskIdInput.value, manualNote: manualNoteInput.value })
    ElMessage.success(t('common.message.saveSuccess'))
  } catch {
    /* http notifies */
  }
}

/* 人工补充检查项 */
const newDim = ref('material')
const newRefName = ref('')
const newReqQty = ref<number | null>(1)

async function addManualItem() {
  if (!selectedKitId.value || !newRefName.value.trim()) {
    ElMessage.warning(t('mes.kittingOps.manualNameRequired'))
    return
  }
  try {
    await addKittingManualLine(selectedKitId.value, {
      checkDim: newDim.value,
      refName: newRefName.value.trim(),
      requiredQty: newReqQty.value,
    })
    newRefName.value = ''
    await loadLinesAndContext()
  } catch {
    /* http notifies */
  }
}

/* 人工确认解锁弹窗 */
const confirmVisible = ref(false)
const confirmSaving = ref(false)
const ackUnknown = ref(false)
const confirmNoteText = ref('')

function openConfirm() {
  ackUnknown.value = false
  confirmNoteText.value = ''
  confirmVisible.value = true
}

async function submitConfirm() {
  if (!selectedKitId.value) return
  confirmSaving.value = true
  try {
    await confirmKitting(selectedKitId.value, { acknowledgeUnknown: ackUnknown.value, note: confirmNoteText.value })
    ElMessage.success(t('mes.kittingOps.confirmDone'))
    confirmVisible.value = false
    await loadLinesAndContext()
  } catch {
    /* http notifies */
  } finally {
    confirmSaving.value = false
  }
}
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="kittingApi"
    perm-prefix="mes:kitting"
    :columns="columns"
    :search-fields="searchFields"
    doc-no-prop="kittingNo"
    :system-fields="['kitting_no']"
  >
    <template #actions>
      <el-button v-permission="['mes:kitting:recalc', 'mes:kitting:edit', 'mes:kitting:confirm']" type="primary" plain @click="openHub">
        {{ t('mes.kittingOps.hubButton') }}
      </el-button>
    </template>
  </LedgerPage>

  <el-drawer v-model="hubVisible" :title="t('mes.kittingOps.hubTitle')" size="var(--bs-layout-drawer-xl)">
    <div v-loading="hubLoading" class="kit-hub">
      <div class="kit-selector-row">
        <el-select v-model="selectedKitId" filterable style="flex: 1" @change="onSelectKit">
          <el-option
            v-for="k in kitOptions"
            :key="k.id"
            :label="`${k.kittingNo} · ${k.projectNo || '-'} (${k.status === 'ready' ? t('mes.kittingOps.readyText') : t('mes.kittingOps.shortageText')})`"
            :value="k.id"
          />
        </el-select>
        <el-button v-permission="['mes:kitting:recalc', 'mes:kitting:edit']" type="primary" :disabled="!selectedKitId" @click="doRecalc">
          {{ t('mes.kittingOps.recalcButton') }}
        </el-button>
      </div>

      <el-card shadow="never">
        <template #header>{{ t('mes.kittingOps.contextTitle') }}</template>
        <el-row :gutter="12">
          <el-col :span="10">
            <el-select v-model="taskIdInput" filterable remote clearable :remote-method="loadTaskOptions" style="width: 100%" :placeholder="t('mes.kittingOps.bindTaskPlaceholder')">
              <el-option v-for="o in taskOpts" :key="o.id" :label="o.label" :value="o.id" />
            </el-select>
          </el-col>
          <el-col :span="14" class="ctx-note-row">
            <el-input v-model="manualNoteInput" :placeholder="t('mes.kittingOps.manualNotePlaceholder')" />
            <el-button @click="saveContext">{{ t('common.action.save') }}</el-button>
          </el-col>
        </el-row>
      </el-card>

      <el-table :data="lines" border size="small">
        <el-table-column :label="t('mes.kittingOps.colDim')" width="110" prop="checkDimLabel" />
        <el-table-column :label="t('mes.kittingOps.colName')" prop="refName" min-width="170" />
        <el-table-column :label="t('mes.kittingOps.colReq')" width="95">
          <template #default="{ row }">{{ row.requiredQty ?? '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('mes.kittingOps.colAvail')" width="95">
          <template #default="{ row }">{{ row.availableQty ?? '-' }}</template>
        </el-table-column>
        <el-table-column :label="t('mes.kittingOps.colResult')" width="105">
          <template #default="{ row }">
            <el-tag v-if="row.checkResult === 'pass'" type="success" size="small">{{ t('mes.kittingOps.result.pass') }}</el-tag>
            <el-tag v-else-if="row.checkResult === 'fail'" type="danger" size="small">{{ t('mes.kittingOps.result.fail') }}</el-tag>
            <el-tag v-else-if="row.checkResult === 'unknown'" type="warning" size="small">{{ t('mes.kittingOps.result.unknown') }}</el-tag>
            <el-tag v-else type="info" size="small">{{ t('mes.kittingOps.result.warn') }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('mes.kittingOps.colReason')" min-width="200">
          <template #default="{ row }">{{ row.reason || row.manualNote || '-' }}</template>
        </el-table-column>
      </el-table>

      <div class="manual-add-row">
        <el-select v-model="newDim" style="width: 130px">
          <el-option value="material" :label="t('mes.kittingOps.dimOpt.material')" />
          <el-option value="tool" :label="t('mes.kittingOps.dimOpt.tool')" />
          <el-option value="instrument" :label="t('mes.kittingOps.dimOpt.instrument')" />
          <el-option value="permit" :label="t('mes.kittingOps.dimOpt.permit')" />
        </el-select>
        <el-input v-model="newRefName" :placeholder="t('mes.kittingOps.manualNamePlaceholder')" style="flex: 1" />
        <el-input-number v-model="newReqQty" :min="0" :controls="false" style="width: 100px" />
        <el-button v-permission="'mes:kitting:edit'" size="small" @click="addManualItem">{{ t('mes.kittingOps.addManualItem') }}</el-button>
      </div>

      <div class="hub-footer">
        <el-button v-permission="'mes:kitting:confirm'" type="primary" :disabled="!selectedKitId" @click="openConfirm">
          {{ t('mes.kittingOps.confirmUnlock') }}
        </el-button>
      </div>
    </div>
  </el-drawer>

  <el-dialog v-model="confirmVisible" :title="t('mes.kittingOps.confirmUnlock')" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-alert type="info" :closable="false" :title="t('mes.kittingOps.confirmTip')" class="mb-3" />
    <el-checkbox v-model="ackUnknown" class="ack-row">
      {{ t('mes.kittingOps.ackUnknown') }}
    </el-checkbox>
    <el-input v-model="confirmNoteText" type="textarea" :rows="3" :placeholder="t('mes.kittingOps.confirmNotePlaceholder')" />
    <template #footer>
      <el-button @click="confirmVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="confirmSaving" @click="submitConfirm">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.kit-hub {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}
.kit-selector-row {
  display: flex;
  gap: var(--bs-space-2);
}
.ctx-note-row {
  display: flex;
  gap: var(--bs-space-2);
}
.manual-add-row {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  align-items: center;
}
.hub-footer {
  display: flex;
  justify-content: flex-end;
  padding-top: var(--bs-space-2);
  border-top: 1px solid var(--bs-color-border-default);
}
.ack-row {
  margin-bottom: var(--bs-space-3);
}
.mb-3 {
  margin-bottom: var(--bs-space-3);
}
</style>
