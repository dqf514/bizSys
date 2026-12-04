<script setup lang="ts">
/** 安全巡检 · 巡检记录 登记 / 编辑 / 提交 弹窗（含逐项结果录入）。 */
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import {
  createSafetyInspection,
  listSafetyPlans,
  submitSafetyInspection,
  updateSafetyInspection,
  type SafetyInspection,
  type SafetyInspectionItem,
  type SafetyPlan,
} from '@/api/safety'

defineOptions({ name: 'InspectionFormDialog' })

const props = defineProps<{
  visible: boolean
  mode: 'create' | 'edit' | 'submit'
  /** 已提交 / 已闭环的记录不可改，仅查看 */
  readOnly: boolean
  target: SafetyInspection | null
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved'): void
}>()

const { t } = useI18n()

interface InspectionFormModel {
  record_no: string
  plan_id: number | null
  area: string
  inspect_date: string
  inspector_name: string
  summary: string
  remark: string
  items: SafetyInspectionItem[]
}

function emptyForm(): InspectionFormModel {
  return {
    record_no: '',
    plan_id: null,
    area: '',
    inspect_date: '',
    inspector_name: '',
    summary: '',
    remark: '',
    items: [],
  }
}

function formFromRow(row: SafetyInspection): InspectionFormModel {
  return {
    record_no: row.recordNo,
    plan_id: row.planId,
    area: row.area,
    inspect_date: row.inspectDate,
    inspector_name: row.inspectorName,
    summary: row.summary,
    remark: row.remark,
    items: (row.items || []).map((it) => ({ ...it })),
  }
}

const form = ref<InspectionFormModel>(emptyForm())
const planOptions = ref<SafetyPlan[]>([])

async function loadPlanOptions() {
  try {
    const data = await listSafetyPlans({ page: 1, size: 200, status: 'all' })
    planOptions.value = data.items ?? []
  } catch {
    /* 计划下拉拉取失败不阻断登记 */
  }
}

/**
 * 打开时按 mode / target 重建表单，并按需拉计划下拉。
 * 与重构前父组件 `openInspectionCreate` / `openInspectionEdit` / `openInspectionSubmit` 等价：
 * 提交模式（`submit`）**不**重新拉计划列表。
 */
watch(
  () => props.visible,
  (v) => {
    if (!v) return
    if (props.mode !== 'create' && props.target) {
      form.value = formFromRow(props.target)
    } else {
      form.value = emptyForm()
    }
    if (props.mode !== 'submit') void loadPlanOptions()
  },
)

function applyPlanItems(planId: number | null) {
  const plan = planOptions.value.find((p) => p.id === planId)
  form.value.area = plan?.targetArea || ''
  form.value.items = (plan?.checkItems || []).map((item) => ({
    item,
    result: 'normal',
    note: '',
  }))
}

function inspectionPayload() {
  const f = form.value
  return {
    recordNo: String(f.record_no || '').trim(),
    planId: f.plan_id,
    planName:
      planOptions.value.find((p) => p.id === f.plan_id)?.name || props.target?.planName || '',
    area: String(f.area || ''),
    inspectDate: f.inspect_date || null,
    inspectorName: String(f.inspector_name || ''),
    itemsJson: (f.items || []) as SafetyInspectionItem[],
    summary: String(f.summary || ''),
    remark: String(f.remark || ''),
  }
}

async function saveInspection(submit: boolean) {
  const f = form.value
  if (submit && !(f.items || []).length) {
    ElMessage.warning(t('safety.inspection.noItems'))
    return
  }
  try {
    if (props.mode === 'create') {
      const created = await createSafetyInspection({
        ...inspectionPayload(),
        status: 'draft',
      })
      if (submit) await submitSafetyInspection(created.id)
      ElMessage.success(t('common.message.createSuccess'))
    } else if (props.target) {
      await updateSafetyInspection(props.target.id, inspectionPayload())
      if (submit) await submitSafetyInspection(props.target.id)
      ElMessage.success(t('common.message.updateSuccess'))
    }
    emit('update:visible', false)
    emit('saved')
  } catch {
    /* http 层已提示 */
  }
}
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    width="var(--bs-layout-dialog-md)"
    :title="
      props.readOnly
        ? t('safety.inspection.detail')
        : props.mode === 'create'
          ? t('safety.inspection.createTitle')
          : props.mode === 'edit'
            ? t('safety.inspection.editTitle')
            : t('safety.inspection.submitAction')
    "
    @update:model-value="emit('update:visible', $event)"
  >
    <el-alert
      v-if="props.mode === 'submit'"
      :title="t('safety.inspection.submitTip')"
      type="info"
      :closable="false"
      show-icon
    />
    <el-form label-position="top" :disabled="props.readOnly">
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('safety.inspection.plan')">
            <el-select
              v-model="form.plan_id"
              style="width: 100%"
              clearable
              :placeholder="t('safety.inspection.noPlan')"
              @change="applyPlanItems"
            >
              <el-option v-for="p in planOptions" :key="p.id" :label="p.name" :value="p.id" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('safety.inspection.no')">
            <el-input v-model="form.record_no" :maxlength="32" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('safety.inspection.area')">
            <el-input
              v-model="form.area"
              :placeholder="t('safety.inspection.placeholderArea')"
              :maxlength="128"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('safety.inspection.date')">
            <el-date-picker
              v-model="form.inspect_date"
              type="date"
              value-format="YYYY-MM-DD"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="t('safety.inspection.inspector')">
        <el-input
          v-model="form.inspector_name"
          :placeholder="t('safety.inspection.placeholderInspector')"
          :maxlength="64"
        />
      </el-form-item>

      <el-form-item :label="t('safety.inspection.items')">
        <div class="inspection-items">
          <div v-for="(it, idx) in form.items" :key="idx" class="inspection-item">
            <span class="inspection-item-name">{{ it.item }}</span>
            <el-radio-group v-model="it.result" size="small">
              <el-radio value="normal">{{ t('safety.inspection.normalLabel') }}</el-radio>
              <el-radio value="abnormal">{{ t('safety.inspection.abnormalLabel') }}</el-radio>
            </el-radio-group>
            <el-input
              v-model="it.note"
              size="small"
              :placeholder="t('safety.inspection.itemNote')"
              class="inspection-item-note"
            />
          </div>
          <el-empty v-if="!form.items.length" :description="t('safety.inspection.noItems')" />
        </div>
      </el-form-item>

      <el-form-item :label="t('safety.inspection.summary')">
        <el-input v-model="form.summary" type="textarea" :rows="2" :maxlength="500" />
      </el-form-item>
      <el-form-item :label="t('common.form.remark')">
        <el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
      <template v-if="!props.readOnly">
        <el-button v-if="props.mode !== 'submit'" @click="saveInspection(false)">
          {{ t('common.action.saveDraft') }}
        </el-button>
        <el-button type="primary" @click="saveInspection(true)">
          {{ t('safety.inspection.submitAction') }}
        </el-button>
      </template>
    </template>
  </el-dialog>
</template>

<style scoped>
.inspection-items {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  width: 100%;
}

.inspection-item {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  flex-wrap: wrap;
}

.inspection-item-name {
  min-width: 140px;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-default);
}

.inspection-item-note {
  flex: 1 1 200px;
  min-width: 160px;
}
</style>
