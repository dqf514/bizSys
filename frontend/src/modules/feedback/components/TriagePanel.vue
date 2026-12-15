<script setup lang="ts">
/**
 * 开发者受理面板：定级（轻重缓急）/ 流转 / 指派 / 标记重复 / 打标签。
 *
 * 只提交**真正改动**的字段 —— 后端用 `UNSET` 区分「没传」与「显式清空」，
 * 前端把「取消定级 / 取消指派 / 清标签」表达成显式空值。
 */
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import RemoteSelect, { type RemoteOption } from '@/components/form/RemoteSelect.vue'
import { userOptions } from '@/api/admin'
import {
  triageFeedback,
  type FeedbackItem,
  type FeedbackSeverity,
  type FeedbackStatus,
  type FeedbackTriagePayload,
} from '@/api/feedback'
import { useFeedbackLabels } from '../composables/useFeedbackLabels'

const props = defineProps<{ feedback: FeedbackItem }>()
const emit = defineEmits<{ (e: 'saved', item: FeedbackItem): void }>()

const { t } = useI18n()
const { severityOptions, statusOptions } = useFeedbackLabels()
const triageStatusOptions = computed(() =>
  statusOptions.value.filter((o) => o.value !== 'closed' || props.feedback.status === 'closed'),
)

const form = reactive({
  severity: '',
  status: 'open' as FeedbackStatus,
  assigneeId: null as number | null,
  duplicateOf: '',
  tags: '',
  comment: '',
})
const busy = ref(false)

/** `userOptions` 返回的是 `UserOption`（无索引签名），映射成 `RemoteOption` 再喂给下拉 */
async function fetchUsers(q: string): Promise<RemoteOption[]> {
  try {
    const opts = await userOptions(q)
    return (opts ?? []).map((o) => ({ id: o.id, label: o.label, sub: o.sub }))
  } catch {
    return []
  }
}

function fill() {
  form.severity = props.feedback.severity || ''
  form.status = props.feedback.status
  form.assigneeId = props.feedback.assigneeId ?? null
  form.duplicateOf = props.feedback.duplicateOf || ''
  form.tags = props.feedback.tags || ''
  form.comment = ''
}

watch(() => props.feedback, fill, { immediate: true, deep: true })

async function save() {
  const data: FeedbackTriagePayload = {}
  if (form.severity !== (props.feedback.severity || '')) data.severity = form.severity as FeedbackSeverity | ''
  if (form.status !== props.feedback.status) data.status = form.status as FeedbackStatus
  if (form.assigneeId !== (props.feedback.assigneeId ?? null)) data.assigneeId = form.assigneeId
  if (form.duplicateOf.trim() !== (props.feedback.duplicateOf || '')) data.duplicateOf = form.duplicateOf.trim()
  if (form.tags.trim() !== (props.feedback.tags || '')) data.tags = form.tags.trim()
  if (form.comment.trim()) data.comment = form.comment.trim()

  if (form.status === 'duplicate' && !form.duplicateOf.trim()) {
    ElMessage.warning(t('feedback.triage.needDuplicateOf'))
    return
  }
  if (!Object.keys(data).length) {
    ElMessage.info(t('feedback.triage.noChange'))
    return
  }

  busy.value = true
  try {
    const res = await triageFeedback(props.feedback.id, data)
    ElMessage.success(t('feedback.triage.saved'))
    emit('saved', res.feedback)
  } catch {
    /* http 层已提示（含 66002 非法流转） */
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <el-card shadow="never" class="fb-triage">
    <template #header>
      <span class="fb-card-title">{{ t('feedback.triage.title') }}</span>
    </template>

    <el-form label-position="top" class="fb-triage-form" @submit.prevent>
      <el-form-item :label="t('feedback.triage.severity')">
        <el-select v-model="form.severity" class="fb-triage-field">
          <el-option v-for="opt in severityOptions" :key="opt.value || 'unset'" :label="opt.label" :value="opt.value" />
        </el-select>
      </el-form-item>

      <el-form-item :label="t('feedback.triage.status')">
        <el-select v-model="form.status" class="fb-triage-field">
          <el-option
            v-for="opt in triageStatusOptions"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
            :disabled="opt.value === 'closed'"
          />
        </el-select>
      </el-form-item>

      <el-form-item :label="t('feedback.triage.assignee')">
        <RemoteSelect
          v-model="form.assigneeId"
          class="fb-triage-field"
          :fetch="fetchUsers"
          :placeholder="t('common.form.placeholderSelect')"
        />
      </el-form-item>

      <el-form-item v-if="form.status === 'duplicate'" :label="t('feedback.triage.duplicateOf')">
        <el-input v-model="form.duplicateOf" maxlength="32" :placeholder="t('feedback.triage.duplicateOfPlaceholder')" />
      </el-form-item>

      <el-form-item :label="t('feedback.triage.tags')">
        <el-input v-model="form.tags" maxlength="255" :placeholder="t('feedback.triage.tagsPlaceholder')" />
      </el-form-item>

      <el-form-item :label="t('feedback.triage.comment')">
        <el-input
          v-model="form.comment"
          type="textarea"
          :rows="3"
          maxlength="5000"
          :placeholder="t('feedback.triage.commentPlaceholder')"
        />
      </el-form-item>

      <el-button type="primary" :loading="busy" @click="save">{{ t('feedback.triage.save') }}</el-button>
    </el-form>
  </el-card>
</template>

<style scoped>
.fb-card-title {
  font-weight: 600;
}

.fb-triage-form {
  max-width: var(--bs-layout-form-max-width);
}

.fb-triage-field {
  width: 100%;
}
</style>
