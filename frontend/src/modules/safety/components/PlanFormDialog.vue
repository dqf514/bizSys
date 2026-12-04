<script setup lang="ts">
/** 安全巡检 · 巡检计划 新增 / 编辑 弹窗。 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { createSafetyPlan, updateSafetyPlan, type SafetyPlan } from '@/api/safety'

defineOptions({ name: 'PlanFormDialog' })

const props = defineProps<{
  visible: boolean
  mode: 'create' | 'edit'
  target: SafetyPlan | null
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved'): void
}>()

const { t } = useI18n()

interface PlanFormModel {
  plan_no: string
  name: string
  plan_type: string
  target_area: string
  check_items: string
  cycle_days: number
  next_date: string
  owner_name: string
  dept_name: string
  status: string
  remark: string
}

function emptyForm(): PlanFormModel {
  return {
    plan_no: '',
    name: '',
    plan_type: 'daily',
    target_area: '',
    check_items: '',
    cycle_days: 1,
    next_date: '',
    owner_name: '',
    dept_name: '',
    status: 'active',
    remark: '',
  }
}

const form = ref<PlanFormModel>(emptyForm())

/** 打开时按 mode / target 重建表单（与重构前父组件 `openPlanCreate` / `openPlanEdit` 同步赋值等价） */
watch(
  () => props.visible,
  (v) => {
    if (!v) return
    if (props.mode === 'edit' && props.target) {
      const row = props.target
      form.value = {
        plan_no: row.planNo,
        name: row.name,
        plan_type: row.planType,
        target_area: row.targetArea,
        check_items: (row.checkItems || []).join('\n'),
        cycle_days: row.cycleDays,
        next_date: row.nextDate,
        owner_name: row.ownerName,
        dept_name: row.deptName,
        status: row.status,
        remark: row.remark,
      }
    } else {
      form.value = emptyForm()
    }
  },
)

const planTypeOptions = computed(() => [
  { label: t('safety.plan.typeDaily'), value: 'daily' },
  { label: t('safety.plan.typeWeekly'), value: 'weekly' },
  { label: t('safety.plan.typeMonthly'), value: 'monthly' },
  { label: t('safety.plan.typeSpecial'), value: 'special' },
])
const planStatusOptions = computed(() => [
  { label: t('safety.plan.statusActive'), value: 'active' },
  { label: t('safety.plan.statusPaused'), value: 'paused' },
  { label: t('safety.plan.statusFinished'), value: 'finished' },
])

async function submitPlan() {
  const f = form.value
  if (!String(f.name || '').trim()) {
    ElMessage.warning(t('common.form.required'))
    return
  }
  const payload = {
    planNo: String(f.plan_no || '').trim(),
    name: String(f.name).trim(),
    planType: f.plan_type,
    targetArea: String(f.target_area || ''),
    checkItems: String(f.check_items || '')
      .split('\n')
      .map((x: string) => x.trim())
      .filter(Boolean),
    cycleDays: Number(f.cycle_days) || 1,
    nextDate: f.next_date || null,
    ownerName: String(f.owner_name || ''),
    deptName: String(f.dept_name || ''),
    status: f.status,
    remark: String(f.remark || ''),
  }
  try {
    if (props.mode === 'create') {
      await createSafetyPlan(payload)
      ElMessage.success(t('common.message.createSuccess'))
    } else if (props.target) {
      await updateSafetyPlan(props.target.id, payload)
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
    :title="props.mode === 'create' ? t('safety.plan.createTitle') : t('safety.plan.editTitle')"
    @update:model-value="emit('update:visible', $event)"
  >
    <el-form label-position="top">
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('safety.plan.no')">
            <el-input v-model="form.plan_no" :maxlength="32" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('safety.plan.name')" required>
            <el-input
              v-model="form.name"
              :placeholder="t('safety.plan.placeholderName')"
              :maxlength="128"
            />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('safety.plan.type')">
            <el-select v-model="form.plan_type" style="width: 100%">
              <el-option v-for="o in planTypeOptions" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('safety.plan.status')">
            <el-select v-model="form.status" style="width: 100%">
              <el-option v-for="o in planStatusOptions" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('safety.plan.area')">
            <el-input
              v-model="form.target_area"
              :placeholder="t('safety.plan.placeholderArea')"
              :maxlength="128"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('safety.plan.cycle')">
            <el-input-number v-model="form.cycle_days" :min="1" :max="365" style="width: 100%" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('safety.plan.nextDate')">
            <el-date-picker
              v-model="form.next_date"
              type="date"
              value-format="YYYY-MM-DD"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('safety.plan.owner')">
            <el-input v-model="form.owner_name" :maxlength="64" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="t('safety.plan.dept')">
        <el-input v-model="form.dept_name" :maxlength="128" />
      </el-form-item>
      <el-form-item :label="t('safety.plan.items')">
        <el-input
          v-model="form.check_items"
          type="textarea"
          :rows="4"
          :placeholder="t('safety.plan.itemsTip')"
        />
      </el-form-item>
      <el-form-item :label="t('common.form.remark')">
        <el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="submitPlan">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>
