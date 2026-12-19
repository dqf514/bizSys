<script setup lang="ts">
/**
 * 项目报价详情（模型中心 0.34.0）。
 *
 * 流转动作不在前端写死：按钮由 `GET /project/quotes/{id}/transitions` 下发的边渲染
 * （`TransitionBar`），执行走 `POST …/transition`。编制人自批会被后端 SoD 守卫拦下（99105）。
 *
 * 0.35.0 起**提交边由审批引擎驱动**（engine-bound，不再出现在 `transitions` 里），
 * 所以「提交审批」是独立按钮，走 `POST /project/quotes/{id}/submit`。
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ObjectPageHeader from '@/components/common/ObjectPageHeader.vue'
import DangerZone from '@/components/common/DangerZone.vue'
import TransitionBar from '@/components/flow/TransitionBar.vue'
import { useFlowCapability } from '@/composables/useFlowCapability'
import { deleteQuote, getQuote, quoteTransitions, submitQuote, transitionQuote } from '@/api/project'
import type { ProjectQuote, TransitionItem } from '@/api/types'

defineOptions({ name: 'QuoteDetail' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const canDelete = computed(() => ['draft', 'rejected', 'void'].includes(quote.value?.status ?? ''))
const { flowEnabled, canSubmit, loaded } = useFlowCapability()

const quoteId = computed(() => Number(route.params.id))
const loading = ref(false)
const acting = ref(false)
const submitting = ref(false)
const quote = ref<ProjectQuote | null>(null)
const transitions = ref<TransitionItem[]>([])

/** 允许提交审批（能力清单未加载完时按状态兜底显示，避免按钮晚到） */
const showSubmit = computed(() => {
  const status = quote.value?.status
  if (!status || !flowEnabled('project_quote')) return false
  if (!loaded.value) return status === 'draft' || status === 'rejected'
  return canSubmit('project_quote', status)
})

async function load() {
  if (!quoteId.value) return
  loading.value = true
  try {
    quote.value = await getQuote(quoteId.value)
  } catch {
    quote.value = null
  } finally {
    loading.value = false
  }
  try {
    transitions.value = (await quoteTransitions(quoteId.value)).items ?? []
  } catch {
    // 没有流转权限的用户看不到操作条，但详情仍应可读
    transitions.value = []
  }
}

onMounted(() => void load())

async function onTransition(action: string, values: Record<string, unknown>) {
  acting.value = true
  try {
    await transitionQuote(quoteId.value, action, values)
    ElMessage.success(t('common.message.operationSuccess'))
    await load()
  } catch {
    /* http notifies */
  } finally {
    acting.value = false
  }
}

async function onSubmit() {
  submitting.value = true
  try {
    await submitQuote(quoteId.value)
    ElMessage.success(t('common.message.submitSuccess'))
    await load()
  } catch {
    /* http notifies */
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div v-loading="loading" class="bs-page bs-page--scroll">
    <ObjectPageHeader
      :title="quote?.projectName || t('project.quote.detail')"
      :status="quote?.status"
      status-prefix="project.quote.status"
      back-to="/project/quotes"
    >
      <template #meta>
        <span v-if="quote" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.projectNo') }}</span>
          <span class="obj-meta-value">{{ quote.projectNo || '-' }}</span>
        </span>
        <span v-if="quote" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.quote.versionNo') }}</span>
          <span class="obj-meta-value">{{ quote.versionNo }}</span>
        </span>
        <span v-if="quote" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.quote.totalAmount') }}</span>
          <span class="obj-meta-value">{{ quote.totalAmount }}</span>
        </span>
        <span v-if="quote?.createByName" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.quote.createByName') }}</span>
          <span class="obj-meta-value">{{ quote.createByName }}</span>
        </span>
      </template>
    </ObjectPageHeader>

    <div v-if="quote" class="bs-page-card quote-card">
      <el-descriptions :column="3" border size="small">
        <el-descriptions-item :label="t('project.name')">{{ quote.projectName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.versionNo')">{{ quote.versionNo }}</el-descriptions-item>
        <el-descriptions-item :label="t('common.form.status')">
          <el-tag size="small" effect="light" round>{{ quote.statusText || quote.status }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.laborHours')">{{ quote.laborHours }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.fixtureHours')">{{ quote.fixtureHours }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.partHours')">{{ quote.partHours }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.rateLabor')">{{ quote.rateLabor }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.cncHours')">{{ quote.cncHours }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.rateCnc')">{{ quote.rateCnc }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.materialCost')">{{ quote.materialCost }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.outsourcedCost')">
          {{ quote.outsourcedCost }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.otherCost')">{{ quote.otherCost }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.totalAmount')">
          <span class="quote-total">{{ quote.totalAmount }}</span>
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.createByName')">
          {{ quote.createByName || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.approvedByName')">
          {{ quote.approvedByName || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.quote.approvedAt')">
          {{ quote.approvedAt || '-' }}
        </el-descriptions-item>
        <el-descriptions-item v-if="quote.rejectReason" :label="t('project.quote.rejectReason')" :span="3">
          {{ quote.rejectReason }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('common.form.remark')" :span="3">
          {{ quote.note || '-' }}
        </el-descriptions-item>
      </el-descriptions>
    </div>

    <div v-if="quote" class="bs-page-card quote-actions">
      <div v-if="showSubmit" class="quote-submit">
        <el-button
          v-permission="'project:quote:submit'"
          type="primary"
          :loading="submitting"
          @click="onSubmit"
        >
          {{ t('common.action.submitApproval') }}
        </el-button>
      </div>
      <TransitionBar
        v-if="transitions.length"
        :items="transitions"
        :loading="acting"
        @select="onTransition"
      />
      <el-empty
        v-else-if="!showSubmit"
        :description="t('project.quote.noTransition')"
        :image-size="60"
      />
    </div>
    <div v-if="quote && canDelete" v-permission="'project:quote:delete'" class="bs-page-card danger-card">
      <DangerZone
        :title="`${quote.projectName || ''} v${quote.versionNo}`"
        :remove="() => deleteQuote(quote!.id)"
        @done="router.push('/project/quotes')"
      />
    </div>
  </div>
</template>

<style scoped>
.danger-card {
  margin-top: var(--bs-space-3);
}

.quote-card {
  margin-bottom: var(--bs-space-3);
}

.quote-actions {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.quote-total {
  font-weight: 600;
  color: var(--bs-color-brand-primary);
}
</style>
