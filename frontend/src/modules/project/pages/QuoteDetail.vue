<script setup lang="ts">
/**
 * 项目报价详情（模型中心 0.34.0）。
 *
 * 流转动作不在前端写死：按钮由 `GET /project/quotes/{id}/transitions` 下发的边渲染
 * （`TransitionBar`），执行走 `POST …/transition`。编制人自批会被后端 SoD 守卫拦下（99105）。
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import PageHeader from '@/components/common/PageHeader.vue'
import BackButton from '@/components/common/BackButton.vue'
import TransitionBar from '@/components/flow/TransitionBar.vue'
import { getQuote, quoteTransitions, transitionQuote } from '@/api/project'
import type { ProjectQuote, TransitionItem } from '@/api/types'

defineOptions({ name: 'QuoteDetail' })

const { t } = useI18n()
const route = useRoute()

const quoteId = computed(() => Number(route.params.id))
const loading = ref(false)
const acting = ref(false)
const quote = ref<ProjectQuote | null>(null)
const transitions = ref<TransitionItem[]>([])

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
</script>

<template>
  <div v-loading="loading" class="bs-page bs-page--scroll">
    <PageHeader :title="quote ? `${quote.projectNo} · ${quote.versionNo}` : t('project.quote.detail')">
      <template #actions>
        <BackButton to="/project/quotes" />
      </template>
    </PageHeader>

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
      <TransitionBar :items="transitions" :loading="acting" @select="onTransition" />
      <el-empty v-if="!transitions.length" :description="t('project.quote.noTransition')" :image-size="60" />
    </div>
  </div>
</template>

<style scoped>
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
