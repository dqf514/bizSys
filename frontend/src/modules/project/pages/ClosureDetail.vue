<script setup lang="ts">
/**
 * 项目结项单详情（模型中心 0.35.0）。
 *
 * 结项三条边全部由审批引擎驱动，`GET …/transitions` 恒空 —— 所以这里**不渲染 TransitionBar**，
 * 主动作只有「提交审批」（`POST /project/closures/{id}/submit`：先过门禁 99119，再发起审批）。
 *
 * 归档后的成本是**快照**（`costSummary` 文本），台账后续再变也不影响已归档单据。
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ObjectPageHeader from '@/components/common/ObjectPageHeader.vue'
import DangerZone from '@/components/common/DangerZone.vue'
import { useFlowCapability } from '@/composables/useFlowCapability'
import { deleteClosure, getClosure, submitClosure } from '@/api/project'
import type { ClosureGate, ProjectClosure } from '@/api/types'

defineOptions({ name: 'ClosureDetail' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const { flowEnabled, canSubmit, loaded } = useFlowCapability()

const closureId = computed(() => Number(route.params.id))
const loading = ref(false)
const submitting = ref(false)
const closure = ref<ProjectClosure | null>(null)

const gates = computed<ClosureGate[]>(() => closure.value?.gates ?? [])

/** 允许提交审批（能力清单未加载完时按状态兜底显示，避免按钮晚到） */
const showSubmit = computed(() => {
  const status = closure.value?.status
  if (!status || !flowEnabled('mc_project_closure')) return false
  if (!loaded.value) return status === 'docs_ready'
  return canSubmit('mc_project_closure', status)
})

/** 归档时的成本快照（JSON 文本）；解析失败就当没有，不影响详情可读 */
const snapshot = computed<Record<string, unknown> | null>(() => {
  const raw = closure.value?.costSummary
  if (!raw) return null
  try {
    const parsed: unknown = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? (parsed as Record<string, unknown>) : null
  } catch {
    return null
  }
})

function num(key: string): string {
  const value = snapshot.value?.[key]
  return typeof value === 'number' ? String(value) : '-'
}

function statusTag(status: string): 'success' | 'warning' | 'info' {
  if (status === 'archived') return 'success'
  if (status === 'approving') return 'warning'
  return 'info'
}

async function load() {
  if (!closureId.value) return
  loading.value = true
  try {
    closure.value = await getClosure(closureId.value)
  } catch {
    closure.value = null
  } finally {
    loading.value = false
  }
}

onMounted(() => void load())

async function onSubmit() {
  submitting.value = true
  try {
    await submitClosure(closureId.value)
    ElMessage.success(t('common.message.submitSuccess'))
    await load()
  } catch {
    // 门禁拦下（99119）时刷新一次，让门禁现状与后端对齐
    await load()
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div v-loading="loading" class="bs-page bs-page--scroll">
    <ObjectPageHeader
      :title="closure ? `${closure.projectNo} · ${t('project.closure.detail')}` : t('project.closure.detail')"
      back-to="/project/closures"
    >
      <template #status>
        <el-tag v-if="closure" size="small" effect="light" round :type="statusTag(String(closure.status))">
          {{ closure.statusText || closure.status }}
        </el-tag>
      </template>
      <template #meta>
        <span v-if="closure?.closeDate" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.closure.closeDate') }}</span>
          <span class="obj-meta-value">{{ closure.closeDate }}</span>
        </span>
        <span v-if="closure?.finalRevision" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.closure.finalRevision') }}</span>
          <span class="obj-meta-value">{{ closure.finalRevision }}</span>
        </span>
        <span v-if="closure?.archivedByName" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.closure.archivedByName') }}</span>
          <span class="obj-meta-value">{{ closure.archivedByName }}</span>
        </span>
      </template>
    </ObjectPageHeader>

    <div v-if="closure" class="bs-page-card closure-card">
      <el-descriptions :column="3" border size="small">
        <el-descriptions-item :label="t('project.projectNo')">{{ closure.projectNo || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.closure.closeDate')">
          {{ closure.closeDate || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('common.form.status')">
          <el-tag size="small" effect="light" round :type="statusTag(String(closure.status))">
            {{ closure.statusText || closure.status }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.closure.finalRevision')">
          {{ closure.finalRevision || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.closure.archivedAt')">
          {{ closure.archivedAt || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.closure.archivedByName')">
          {{ closure.archivedByName || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.closure.archiveList')" :span="3">
          {{ closure.archiveList || '-' }}
        </el-descriptions-item>
        <el-descriptions-item v-if="closure.rejectReason" :label="t('project.closure.rejectReason')" :span="3">
          {{ closure.rejectReason }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('common.form.remark')" :span="3">
          {{ closure.remark || '-' }}
        </el-descriptions-item>
      </el-descriptions>
    </div>

    <!-- 结项门禁：未全通过时提交会被服务端拒绝（99119） -->
    <div v-if="closure" class="bs-page-card closure-card">
      <div class="closure-section-title">{{ t('project.closure.gates.title') }}</div>
      <div v-for="gate in gates" :key="gate.code" class="closure-gate">
        <el-tag size="small" effect="light" round :type="gate.passed ? 'success' : 'danger'">
          {{ gate.passed ? t('project.closure.gates.passed') : t('project.closure.gates.blocked') }}
        </el-tag>
        <span class="closure-gate-label">{{ gate.label }}</span>
        <span class="closure-gate-detail">{{ gate.detail }}</span>
      </div>
      <el-empty v-if="!gates.length" :description="t('project.closure.gates.hint')" :image-size="40" />
    </div>

    <div v-if="closure && snapshot" class="bs-page-card closure-card">
      <div class="closure-section-title">{{ t('project.closure.costSummary') }}</div>
      <el-descriptions :column="3" border size="small">
        <el-descriptions-item :label="t('project.cost.summary.baseline')">{{ num('baseline') }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.cost.summary.actual')">{{ num('actual') }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.cost.summary.total')">{{ num('total') }}</el-descriptions-item>
      </el-descriptions>
    </div>

    <div v-if="closure" class="bs-page-card closure-actions">
      <el-alert :title="t('project.closure.submitTip')" type="info" :closable="false" />
      <el-button
        v-if="showSubmit"
        v-permission="'project:closure:submit'"
        type="primary"
        :loading="submitting"
        @click="onSubmit"
      >
        {{ t('common.action.submitApproval') }}
      </el-button>
      <el-empty v-else :description="t('project.closure.noTransition')" :image-size="60" />
    </div>

    <div v-if="closure && closure.status === 'docs_ready'" v-permission="'project:closure:delete'" class="bs-page-card danger-card">
      <DangerZone
        :title="closure.projectNo || ''"
        :remove="() => deleteClosure(closure!.id)"
        @done="router.push('/project/closures')"
      />
    </div>
  </div>
</template>

<style scoped>
.danger-card {
  margin-top: var(--bs-space-3);
}

.closure-card {
  margin-bottom: var(--bs-space-3);
}

.closure-section-title {
  margin-bottom: var(--bs-space-2);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.closure-gate {
  display: flex;
  align-items: baseline;
  gap: var(--bs-space-2);
  padding: var(--bs-space-1) 0;
}

.closure-gate-label {
  flex: none;
  color: var(--bs-color-fg-default);
}

.closure-gate-detail {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.closure-actions {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  align-items: flex-start;
}
</style>
