<script setup lang="ts">
/**
 * 项目报价填报弹窗（模型中心 0.34.0）。
 *
 * 页脚两个按钮（CLAUDE.md「草稿 / 提交审批」）：左「保存草稿」只落库、右「提交审批」
 * 落库后**立即**调 `POST /project/quotes/{id}/submit` 发起审批（0.35.0 起提交边由审批引擎驱动）。
 *
 * 合计**不提交**：服务端是唯一口径（`project/service.py::quote_total`），这里只做预览，
 * 提交后以服务端返回的 `totalAmount` 为准。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ProjectSelect from './ProjectSelect.vue'
import { useFlowCapability } from '@/composables/useFlowCapability'
import { createQuote, listRateCards, submitQuote, updateQuote } from '@/api/project'
import type { ProjectQuote, RateCardItem } from '@/api/types'

defineOptions({ name: 'QuoteForm' })

const props = defineProps<{
  visible: boolean
  /** null = 新建 */
  quote: ProjectQuote | null
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved', quote: ProjectQuote, submitted: boolean): void
}>()

const { t } = useI18n()
const loading = ref(false)
/** 流程总开关关闭时只留「保存草稿」（报价不允许人工直通，提交会被 70006 拦） */
const { flowEnabled } = useFlowCapability()

const form = reactive({
  projectId: null as number | null,
  versionNo: '',
  laborHours: 0,
  cncHours: 0,
  fixtureHours: 0,
  partHours: 0,
  rateLabor: 0,
  rateCnc: 0,
  materialCost: 0,
  outsourcedCost: 0,
  otherCost: 0,
  note: '',
})

function fill(q: ProjectQuote | null) {
  form.projectId = q?.projectId ?? null
  form.versionNo = q?.versionNo ?? ''
  form.laborHours = q?.laborHours ?? 0
  form.cncHours = q?.cncHours ?? 0
  form.fixtureHours = q?.fixtureHours ?? 0
  form.partHours = q?.partHours ?? 0
  form.rateLabor = q?.rateLabor ?? 0
  form.rateCnc = q?.rateCnc ?? 0
  form.materialCost = q?.materialCost ?? 0
  form.outsourcedCost = q?.outsourcedCost ?? 0
  form.otherCost = q?.otherCost ?? 0
  form.note = q?.note ?? ''
}

watch(
  () => [props.visible, props.quote] as const,
  ([visible, quote]) => {
    if (visible) fill(quote)
  },
  { immediate: true },
)

/** 预览口径与服务端一致；最终以服务端返回为准 */
const totalPreview = computed(() => {
  const labor = (form.laborHours + form.fixtureHours + form.partHours) * form.rateLabor
  const total = labor + form.cncHours * form.rateCnc + form.materialCost + form.outsourcedCost + form.otherCost
  return Math.round(total * 100) / 100
})

const personCards = ref<RateCardItem[]>([])
const equipmentCards = ref<RateCardItem[]>([])
const laborCardName = ref('')
const cncCardName = ref('')

onMounted(async () => {
  try {
    const d = await listRateCards()
    const all = d.items || []
    personCards.value = all.filter((c) => c.category === 'person' && c.hourRate > 0)
    equipmentCards.value = all.filter((c) => c.category === 'equipment' && c.hourRate > 0)
  } catch {
    personCards.value = []
    equipmentCards.value = []
  }
})

function applyLaborCard(name: string | undefined) {
  const hit = personCards.value.find((c) => c.name === name)
  if (hit) form.rateLabor = hit.hourRate
}

function applyCncCard(name: string | undefined) {
  const hit = equipmentCards.value.find((c) => c.name === name)
  if (hit) form.rateCnc = hit.hourRate
}

async function save(submit: boolean) {
  if (!form.projectId) {
    ElMessage.warning(t('project.quote.projectRequired'))
    return
  }
  if (!form.versionNo.trim()) {
    ElMessage.warning(t('project.quote.versionRequired'))
    return
  }
  loading.value = true
  const payload = {
    projectId: form.projectId,
    versionNo: form.versionNo.trim(),
    laborHours: form.laborHours,
    cncHours: form.cncHours,
    fixtureHours: form.fixtureHours,
    partHours: form.partHours,
    rateLabor: form.rateLabor,
    rateCnc: form.rateCnc,
    materialCost: form.materialCost,
    outsourcedCost: form.outsourcedCost,
    otherCost: form.otherCost,
    note: form.note,
    version: props.quote?.version,
  }
  try {
    let saved = props.quote
      ? await updateQuote(props.quote.id, payload)
      : await createQuote(payload)
    ElMessage.success(t('common.message.saveSuccess'))
    if (submit) {
      // 0.35.0 起提交边由审批引擎驱动：走 `POST …/submit`（人工 transition 会报 67007）
      saved = await submitQuote(saved.id)
      ElMessage.success(t('common.message.submitSuccess'))
    }
    emit('saved', saved, submit)
    emit('update:visible', false)
  } catch {
    /* http notifies */
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    :title="props.quote ? t('project.quote.edit') : t('project.quote.create')"
    width="var(--bs-layout-dialog-lg)"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <el-alert :title="t('project.quote.totalHint')" type="info" :closable="false" class="quote-hint" />
    <el-form :model="form" label-width="110px">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="t('project.quote.projectId')">
            <ProjectSelect v-model="form.projectId" :placeholder="t('project.quote.selectProject')" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.quote.versionNo')">
            <el-input v-model="form.versionNo" maxlength="32" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('project.quote.laborHours')">
            <el-input-number v-model="form.laborHours" :min="0" :precision="2" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('project.quote.fixtureHours')">
            <el-input-number v-model="form.fixtureHours" :min="0" :precision="2" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('project.quote.partHours')">
            <el-input-number v-model="form.partHours" :min="0" :precision="2" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('project.quote.rateLabor')">
            <div class="rate-field">
              <el-select
                v-model="laborCardName"
                clearable
                filterable
                size="small"
                :placeholder="t('project.quote.pickRateCard')"
                @change="applyLaborCard"
              >
                <el-option v-for="c in personCards" :key="c.name" :label="c.name" :value="c.name" />
              </el-select>
              <el-input-number v-model="form.rateLabor" :min="0" :precision="2" style="width: 100%" />
            </div>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('project.quote.cncHours')">
            <el-input-number v-model="form.cncHours" :min="0" :precision="2" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('project.quote.rateCnc')">
            <div class="rate-field">
              <el-select
                v-model="cncCardName"
                clearable
                filterable
                size="small"
                :placeholder="t('project.quote.pickRateCard')"
                @change="applyCncCard"
              >
                <el-option v-for="c in equipmentCards" :key="c.name" :label="c.name" :value="c.name" />
              </el-select>
              <el-input-number v-model="form.rateCnc" :min="0" :precision="2" style="width: 100%" />
            </div>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('project.quote.materialCost')">
            <el-input-number v-model="form.materialCost" :min="0" :precision="2" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('project.quote.outsourcedCost')">
            <el-input-number v-model="form.outsourcedCost" :min="0" :precision="2" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('project.quote.otherCost')">
            <el-input-number v-model="form.otherCost" :min="0" :precision="2" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('project.quote.totalAmount')">
            <span class="quote-total">{{ totalPreview }}</span>
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('common.form.remark')">
            <el-input v-model="form.note" type="textarea" :rows="2" maxlength="2000" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button :loading="loading" @click="save(false)">{{ t('common.action.saveDraft') }}</el-button>
      <el-button
        v-if="flowEnabled('project_quote')"
        v-permission="'project:quote:submit'"
        type="primary"
        :loading="loading"
        @click="save(true)"
      >
        {{ t('common.action.submitApproval') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.quote-hint {
  margin-bottom: var(--bs-space-3);
}

.quote-total {
  font-weight: 600;
  color: var(--bs-color-brand-primary);
}

.rate-field {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-1);
  width: 100%;
}
</style>
