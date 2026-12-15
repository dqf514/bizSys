<script setup lang="ts">
/** 任务详情「样品」页签：样品列表 + 出入库登记 / 样品增改删弹窗。 */
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type FormInstance } from 'element-plus'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import {
  addTaskSample,
  cancelSampleStock,
  deleteTaskSample,
  sampleFlow,
  updateTaskSample,
} from '@/api/task'
import type { TaskSample } from '@/api/types'

defineOptions({ name: 'TaskDetailSamplesTab' })

const props = defineProps<{
  taskId: number
  samples: TaskSample[]
  canMaintainSamples: boolean
  isDraft: boolean
}>()

const emit = defineEmits<{
  /** 样品增删改 / 出入库登记成功后触发，外层刷新任务详情并通知列表 */
  (e: 'reload'): void
}>()

const { t } = useI18n()
const router = useRouter()

const sampleColumns: ListColumn[] = [
  { prop: 'sampleNo', labelKey: 'task.task.sampleNo', width: 130, sortable: 'local' },
  { prop: 'name', labelKey: 'task.task.sampleName', minWidth: 130, sortable: 'local' },
  { prop: 'model', labelKey: 'task.task.sampleModel', width: 110, sortable: 'local' },
  { prop: 'vin', labelKey: 'task.task.sampleVin', width: 140, sortable: 'local' },
  { prop: 'vehicleType', labelKey: 'task.task.sampleVehicleType', width: 110 },
  { prop: 'sampleDate', labelKey: 'task.task.sampleDate', width: 110, sortable: 'local' },
  { prop: 'inStock', labelKey: 'task.task.sampleInStock', width: 150 },
  { prop: '__operate', labelKey: 'common.action.operate', width: 130, fixed: 'right', align: 'center' },
]

async function doSampleFlow(row: TaskSample, action: 'in' | 'out') {
  if (!row.id) return
  const msg = action === 'in' ? t('task.task.inConfirm') : t('task.task.outConfirm')
  try {
    await ElMessageBox.confirm(msg, t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    // 登记生成待确认出入库单；inStock 由采购侧确认后回写
    const data = await sampleFlow(row.id, action)
    row.pendingOrder = data.pendingOrder ?? null
    ElMessage.success(t('task.task.stockRegisterSuccess'))
    emit('reload')
  } catch {
    /* http notifies */
  }
}

/* ---------- 样品维护 ---------- */
const sampleVisible = ref(false)
const sampleSaving = ref(false)
const sampleFormRef = ref<FormInstance>()
const editingSampleId = ref<number | null>(null)
/** 编辑中的样品有待确认出入库单 → 库存状态只读（只能由单据确认回写） */
const editingSamplePending = ref(false)
const sampleForm = reactive({
  name: '',
  model: '',
  vin: '',
  vehicleType: '',
  sampleDate: '',
  inStock: 'in' as 'in' | 'out',
})

function openSampleCreate() {
  editingSampleId.value = null
  editingSamplePending.value = false
  Object.assign(sampleForm, { name: '', model: '', vin: '', vehicleType: '', sampleDate: '', inStock: 'in' })
  sampleVisible.value = true
}

function openSampleEdit(row: TaskSample) {
  editingSampleId.value = row.id ?? null
  editingSamplePending.value = !!row.pendingOrder
  Object.assign(sampleForm, {
    name: row.name ?? '',
    model: row.model ?? '',
    vin: row.vin ?? '',
    vehicleType: row.vehicleType ?? '',
    sampleDate: row.sampleDate ?? '',
    inStock: row.inStock === 'out' ? 'out' : 'in',
  })
  sampleVisible.value = true
}

async function saveSample() {
  if (!sampleFormRef.value) return
  const ok = await sampleFormRef.value.validate().catch(() => false)
  if (!ok) return
  sampleSaving.value = true
  try {
    const payload = {
      name: sampleForm.name,
      model: sampleForm.model,
      vin: sampleForm.vin,
      vehicleType: sampleForm.vehicleType,
      sampleDate: sampleForm.sampleDate || undefined,
      inStock: sampleForm.inStock,
    }
    if (editingSampleId.value) await updateTaskSample(editingSampleId.value, payload as never)
    else await addTaskSample(props.taskId, payload as never)
    ElMessage.success(t('common.message.saveSuccess'))
    sampleVisible.value = false
    emit('reload')
  } catch {
    /* http notifies */
  } finally {
    sampleSaving.value = false
  }
}

async function removeSample(row: TaskSample) {
  if (!row.id) return
  try {
    await ElMessageBox.confirm(t('task.task.deleteSampleConfirm'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteTaskSample(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    emit('reload')
  } catch {
    /* http notifies */
  }
}

/* ---------- 内嵌表格操作列（ActionBar） ---------- */
function sampleRowActions(row: TaskSample): ActionItem[] {
  const acts: ActionItem[] = []
  const pending = row.pendingOrder
  if (pending) {
    acts.push({ key: 'goStockOrder', tip: 'task.sample.goStockOrder', icon: 'Tickets' })
    acts.push({ key: 'cancelStock', tip: 'task.task.cancelStock', icon: 'CircleClose', perm: 'task:edit' })
  } else {
    if (row.inStock !== 'in') acts.push({ key: 'sampleIn', tip: 'task.task.sampleIn', icon: 'Download' })
    if (row.inStock === 'in') acts.push({ key: 'sampleOut', tip: 'task.task.sampleOut', icon: 'Upload' })
  }
  if (props.canMaintainSamples) acts.push({ key: 'edit', tip: 'common.action.edit', perm: 'task:edit' })
  if (props.isDraft && !pending) {
    acts.push({
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'task:edit',
      dangerRequest: () => ({
        title: row.sampleNo || String(row.id),
        remove: () => deleteTaskSample(row.id!),
        onDone: () => emit('reload'),
      }),
    })
  }
  return acts
}

function onSampleRowAction(key: string, row: TaskSample) {
  if (key === 'sampleIn') void doSampleFlow(row, 'in')
  else if (key === 'sampleOut') void doSampleFlow(row, 'out')
  else if (key === 'goStockOrder') openSampleStockOrder(row)
  else if (key === 'cancelStock') void cancelSampleStockReg(row)
  else if (key === 'edit') openSampleEdit(row)
  else if (key === 'delete') void removeSample(row)
}

function openSampleStockOrder(row: TaskSample) {
  if (!row.pendingOrder) return
  router.push({ path: '/procurement/stock', query: { detail: row.pendingOrder.id } })
}

async function cancelSampleStockReg(row: TaskSample) {
  if (!row.id || !row.pendingOrder) return
  try {
    await ElMessageBox.confirm(t('task.task.cancelStockTip'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await cancelSampleStock(row.id)
    row.pendingOrder = null
    ElMessage.success(t('common.message.deleteSuccess'))
    emit('reload')
  } catch {
    /* http notifies */
  }
}
</script>

<template>
  <div v-if="props.canMaintainSamples" class="tab-toolbar">
    <el-button v-permission="'task:edit'" size="small" type="primary" plain @click="openSampleCreate">
      {{ t('task.task.registerSample') }}
    </el-button>
  </div>
  <ResponsiveTable
    :columns="sampleColumns"
    :data="props.samples"
    :show-pagination="false"
  >
    <template #cell="{ row, col }">
      <template v-if="col.prop === 'inStock'">
        <StatusTag :status="String(row.inStock)" i18n-prefix="task.task.sampleStatus" />
        <el-tag v-if="row.pendingOrder" size="small" type="warning" class="pending-tag">
          {{ row.pendingOrder.orderType === 'in' ? t('task.sample.pendingIn') : t('task.sample.pendingOut') }}
        </el-tag>
      </template>
      <ActionBar
        v-else-if="col.prop === '__operate'"
        :actions="sampleRowActions(row)"
        @select="(key: string) => onSampleRowAction(key, row)"
      />
      <span v-else>{{ (row as unknown as Record<string, unknown>)[col.prop] ?? '-' }}</span>
    </template>
    <template #cardFooter="{ row }">
      <ActionBar
        :actions="sampleRowActions(row)"
        @select="(key: string) => onSampleRowAction(key, row)"
      />
    </template>
  </ResponsiveTable>

  <!-- 样品维护弹窗 -->
  <el-dialog
    v-model="sampleVisible"
    :title="editingSampleId ? t('task.task.editSample') : t('task.task.registerSample')"
    width="var(--bs-layout-dialog-md)"
    append-to-body
  >
    <el-form ref="sampleFormRef" :model="sampleForm" label-width="110px">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item
            :label="t('task.task.sampleName')"
            prop="name"
            :rules="[{ required: true, message: t('common.form.required') }]"
          >
            <el-input v-model="sampleForm.name" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.sampleModel')" prop="model">
            <el-input v-model="sampleForm.model" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.sampleVin')" prop="vin">
            <el-input v-model="sampleForm.vin" />
            <div class="form-tip">{{ t('task.task.sampleVinTip') }}</div>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.sampleVehicleType')" prop="vehicleType">
            <el-input v-model="sampleForm.vehicleType" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.sampleDate')" prop="sampleDate">
            <el-date-picker v-model="sampleForm.sampleDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.sampleInStock')" prop="inStock">
            <el-radio-group v-model="sampleForm.inStock" :disabled="editingSamplePending">
              <el-radio value="in">{{ t('task.task.sampleStatusIn') }}</el-radio>
              <el-radio value="out">{{ t('task.task.sampleStatusOut') }}</el-radio>
            </el-radio-group>
            <div v-if="editingSamplePending" class="form-tip">{{ t('task.task.stockPendingTip') }}</div>
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="sampleVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="sampleSaving" @click="saveSample">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.tab-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: var(--bs-space-2);
}

.pending-tag {
  margin-left: var(--bs-space-1);
}

.form-tip {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  line-height: 1.4;
}
</style>
