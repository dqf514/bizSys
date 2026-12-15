<script setup lang="ts">
/** 任务详情「检测条目」页签：条目列表 + 条目增改删弹窗。 */
import { reactive, ref } from 'vue'
import { ElMessage, ElMessageBox, type FormInstance } from 'element-plus'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import { useDictOptions } from '@/composables/useDict'
import { addTaskItem, deleteTaskItem, updateTaskItem } from '@/api/task'
import type { TaskItem } from '@/api/types'

defineOptions({ name: 'TaskDetailItemsTab' })

const props = defineProps<{
  taskId: number
  items: TaskItem[]
  canMaintainItems: boolean
  isDraft: boolean
}>()

const emit = defineEmits<{
  /** 条目增删改成功后触发，外层刷新任务详情并通知列表 */
  (e: 'reload'): void
}>()

const { t } = useI18n()
const blockOpts = useDictOptions('biz_block')

const itemColumns: ListColumn[] = [
  { prop: 'itemCode', labelKey: 'task.task.itemCode', width: 120, sortable: 'local' },
  { prop: 'name', labelKey: 'task.task.itemName', minWidth: 140, sortable: 'local' },
  { prop: 'std', labelKey: 'task.task.itemStd', minWidth: 110 },
  { prop: 'dept', labelKey: 'task.task.itemDept', width: 110, sortable: 'local' },
  { prop: 'inspector', labelKey: 'task.task.itemInspector', width: 100, sortable: 'local' },
  { prop: 'qty', labelKey: 'task.task.itemQty', width: 80, sortable: 'local' },
  { prop: 'reportNo', labelKey: 'task.task.itemReportNo', width: 130, sortable: 'local' },
  { prop: 'reportStatus', labelKey: 'task.task.itemReportStatus', width: 120 },
  { prop: '__operate', labelKey: 'common.action.operate', width: 90, fixed: 'right', align: 'center' },
]

/* ---------- 条目维护 ---------- */
const itemVisible = ref(false)
const itemSaving = ref(false)
const itemFormRef = ref<FormInstance>()
const editingItemId = ref<number | null>(null)
const itemForm = reactive({
  itemCode: '',
  name: '',
  std: '',
  dept: '',
  inspector: '',
  qty: 1 as number,
  settleType: '',
  needReport: false,
})

function openItemCreate() {
  editingItemId.value = null
  Object.assign(itemForm, {
    itemCode: '',
    name: '',
    std: '',
    dept: '',
    inspector: '',
    qty: 1,
    settleType: '',
    needReport: false,
  })
  itemVisible.value = true
}

function openItemEdit(row: TaskItem) {
  editingItemId.value = row.id ?? null
  Object.assign(itemForm, {
    itemCode: row.itemCode ?? '',
    name: row.name ?? '',
    std: row.std ?? '',
    dept: row.dept ?? '',
    inspector: row.inspector ?? '',
    qty: Number(row.qty) || 0,
    settleType: row.settleType ?? '',
    needReport: Boolean(row.needReport),
  })
  itemVisible.value = true
}

async function saveItem() {
  if (!itemFormRef.value) return
  const ok = await itemFormRef.value.validate().catch(() => false)
  if (!ok) return
  itemSaving.value = true
  try {
    const payload = {
      itemCode: itemForm.itemCode,
      name: itemForm.name,
      std: itemForm.std,
      dept: itemForm.dept,
      inspector: itemForm.inspector,
      qty: Number(itemForm.qty) || 0,
      settleType: itemForm.settleType,
      needReport: itemForm.needReport ? 1 : 0,
    }
    if (editingItemId.value) await updateTaskItem(editingItemId.value, payload as never)
    else await addTaskItem(props.taskId, payload as never)
    ElMessage.success(t('common.message.saveSuccess'))
    itemVisible.value = false
    emit('reload')
  } catch {
    /* http notifies */
  } finally {
    itemSaving.value = false
  }
}

async function removeItem(row: TaskItem) {
  if (!row.id) return
  try {
    await ElMessageBox.confirm(t('task.task.deleteItemConfirm'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteTaskItem(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    emit('reload')
  } catch {
    /* http notifies */
  }
}

/* ---------- 内嵌表格操作列（ActionBar） ---------- */
function itemRowActions(row: TaskItem): ActionItem[] {
  const acts: ActionItem[] = []
  if (props.canMaintainItems) acts.push({ key: 'edit', tip: 'common.action.edit', perm: 'task:edit' })
  if (props.isDraft) {
    acts.push({
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'task:edit',
      dangerRequest: () => ({
        title: row.name || String(row.id),
        remove: () => deleteTaskItem(row.id!),
        onDone: () => emit('reload'),
      }),
    })
  }
  return acts
}

function onItemRowAction(key: string, row: TaskItem) {
  if (key === 'edit') openItemEdit(row)
  else if (key === 'delete') void removeItem(row)
}
</script>

<template>
  <div v-if="props.canMaintainItems" class="tab-toolbar">
    <el-button v-permission="'task:edit'" size="small" type="primary" plain @click="openItemCreate">
      {{ t('task.task.addItem') }}
    </el-button>
  </div>
  <ResponsiveTable
    :columns="itemColumns"
    :data="props.items"
    :show-pagination="false"
  >
    <template #cell="{ row, col }">
      <template v-if="col.prop === 'reportStatus'">
        <StatusTag
          v-if="row.reportStatus"
          :status="String(row.reportStatus)"
          i18n-prefix="report.report.status"
        />
        <span v-else>-</span>
      </template>
      <ActionBar
        v-else-if="col.prop === '__operate'"
        :actions="itemRowActions(row as TaskItem)"
        @select="(key: string) => onItemRowAction(key, row)"
      />
      <span v-else>{{ (row as unknown as Record<string, unknown>)[col.prop] ?? '-' }}</span>
    </template>
    <template #cardFooter="{ row }">
      <ActionBar
        v-if="props.canMaintainItems || props.isDraft"
        :actions="itemRowActions(row as TaskItem)"
        @select="(key: string) => onItemRowAction(key, row)"
      />
    </template>
  </ResponsiveTable>

  <!-- 条目维护弹窗 -->
  <el-dialog
    v-model="itemVisible"
    :title="editingItemId ? t('task.task.editItem') : t('task.task.addItem')"
    width="var(--bs-layout-dialog-md)"
    append-to-body
  >
    <el-form ref="itemFormRef" :model="itemForm" label-width="110px">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="t('task.task.itemCode')" prop="itemCode">
            <el-input v-model="itemForm.itemCode" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item
            :label="t('task.task.itemName')"
            prop="name"
            :rules="[{ required: true, message: t('common.form.required') }]"
          >
            <el-input v-model="itemForm.name" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.itemStd')" prop="std">
            <el-input v-model="itemForm.std" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.itemDept')" prop="dept">
            <el-select v-model="itemForm.dept" clearable filterable style="width: 100%">
              <el-option v-for="o in blockOpts.opts.value" :key="o.value" :label="o.label" :value="o.label" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.itemInspector')" prop="inspector">
            <el-input v-model="itemForm.inspector" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.itemQty')" prop="qty">
            <el-input v-model="itemForm.qty" :min="0" controls-position="right" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.itemSettleType')" prop="settleType">
            <el-input v-model="itemForm.settleType" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('task.task.itemNeedReport')" prop="needReport">
            <el-switch v-model="itemForm.needReport" />
            <div class="form-tip">{{ t('task.task.needReportTip') }}</div>
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="itemVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="itemSaving" @click="saveItem">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.tab-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: var(--bs-space-2);
}

.form-tip {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  line-height: 1.4;
}
</style>
