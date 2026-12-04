<script setup lang="ts">
/** 安全巡检 · 隐患上报弹窗。 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { createSafetyHazard } from '@/api/safety'

defineOptions({ name: 'HazardFormDialog' })

const props = defineProps<{
  visible: boolean
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved'): void
}>()

const { t } = useI18n()

interface HazardFormModel {
  description: string
  level: string
  source: string
  responsible_name: string
  deadline: string
  remark: string
}

function emptyForm(): HazardFormModel {
  return {
    description: '',
    level: 'medium',
    source: 'manual',
    responsible_name: '',
    deadline: '',
    remark: '',
  }
}

const form = ref<HazardFormModel>(emptyForm())

/** 打开时重置表单（与重构前父组件 `openHazardCreate` 等价） */
watch(
  () => props.visible,
  (v) => {
    if (!v) return
    form.value = emptyForm()
  },
)

const levelOptions = computed(() => [
  { label: t('safety.hazard.levelLow'), value: 'low' },
  { label: t('safety.hazard.levelMedium'), value: 'medium' },
  { label: t('safety.hazard.levelHigh'), value: 'high' },
  { label: t('safety.hazard.levelCritical'), value: 'critical' },
])
const hazardSourceOptions = computed(() => [
  { label: t('safety.hazard.sourceInspection'), value: 'inspection' },
  { label: t('safety.hazard.sourceManual'), value: 'manual' },
])

async function submitHazard() {
  const f = form.value
  if (!String(f.description || '').trim()) {
    ElMessage.warning(t('common.form.required'))
    return
  }
  try {
    await createSafetyHazard({
      description: String(f.description).trim(),
      level: f.level,
      source: f.source,
      responsibleName: String(f.responsible_name || ''),
      deadline: f.deadline || null,
      remark: String(f.remark || ''),
    })
    ElMessage.success(t('common.message.createSuccess'))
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
    width="var(--bs-layout-dialog-sm)"
    :title="t('safety.hazard.createTitle')"
    @update:model-value="emit('update:visible', $event)"
  >
    <el-form label-position="top">
      <el-form-item :label="t('safety.hazard.description')" required>
        <el-input
          v-model="form.description"
          type="textarea"
          :rows="3"
          :placeholder="t('safety.hazard.placeholderDesc')"
          :maxlength="500"
        />
      </el-form-item>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('safety.hazard.level')">
            <el-select v-model="form.level" style="width: 100%">
              <el-option v-for="o in levelOptions" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('safety.hazard.source')">
            <el-select v-model="form.source" style="width: 100%">
              <el-option v-for="o in hazardSourceOptions" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item :label="t('safety.hazard.responsible')">
            <el-input
              v-model="form.responsible_name"
              :placeholder="t('safety.hazard.placeholderResponsible')"
              :maxlength="64"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('safety.hazard.deadline')">
            <el-date-picker
              v-model="form.deadline"
              type="date"
              value-format="YYYY-MM-DD"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="t('common.form.remark')">
        <el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="255" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="submitHazard">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>
