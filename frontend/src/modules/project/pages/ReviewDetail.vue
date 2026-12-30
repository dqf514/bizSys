<script setup lang="ts">
/**
 * 项目评审详情（模型中心 0.35.0）。
 *
 * 两块内容：① 轮次信息 + 统一状态机操作条（`close` 边带「无未关闭意见」守卫）；
 * ② 评审意见子表（关闭意见必须填关闭证据）。
 *
 * 关闭评审后整张单据变成证据：意见不再允许新增 / 编辑 / 关闭 / 重新打开。
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ObjectPageHeader from '@/components/common/ObjectPageHeader.vue'
import DangerZone from '@/components/common/DangerZone.vue'
import TransitionBar from '@/components/flow/TransitionBar.vue'
import ReviewItemTable from '../components/ReviewItemTable.vue'
import { useDictOptions } from '@/composables/useDict'
import { deleteReview, downloadReviewAttachment, getReview, reviewTransitions, transitionReview } from '@/api/project'
import type { ProjectReview, TransitionItem } from '@/api/types'

defineOptions({ name: 'ReviewDetail' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const conclusionDict = useDictOptions('mc_review_conclusion')

const reviewId = computed(() => Number(route.params.id))
const loading = ref(false)
const acting = ref(false)
const review = ref<ProjectReview | null>(null)
const transitions = ref<TransitionItem[]>([])

const items = computed(() => review.value?.items ?? [])
const readonly = computed(() => review.value?.status !== 'open')

const CONCLUSION_KEYS: Record<string, string> = {
  pending: 'project.review.conclusionLabel.pending',
  pass: 'project.review.conclusionLabel.pass',
  conditional: 'project.review.conclusionLabel.conditional',
  fail: 'project.review.conclusionLabel.fail',
}

function conclusionLabel(value: string): string {
  const hit = conclusionDict.opts.value.find((o) => o.value === value)
  if (hit) return hit.label
  const key = CONCLUSION_KEYS[value]
  return key ? t(key) : value || '-'
}

async function load() {
  if (!reviewId.value) return
  loading.value = true
  try {
    review.value = await getReview(reviewId.value)
  } catch {
    review.value = null
  } finally {
    loading.value = false
  }
  try {
    transitions.value = (await reviewTransitions(reviewId.value)).items ?? []
  } catch {
    // 没有流转权限的用户看不到操作条，但详情仍应可读
    transitions.value = []
  }
}

onMounted(() => void load())

async function onTransition(action: string, values: Record<string, unknown>) {
  acting.value = true
  try {
    await transitionReview(reviewId.value, action, values)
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
    <ObjectPageHeader
      :title="
        review
          ? `${review.projectNo} · ${t('project.review.roundNo')} ${review.roundNo}`
          : t('project.review.detail')
      "
      back-to="/project/reviews"
    >
      <template #status>
        <el-tag v-if="review" size="small" effect="light" round :type="review.status === 'closed' ? 'success' : 'info'">
          {{ review.statusText || review.status }}
        </el-tag>
      </template>
      <template #meta>
        <span v-if="review?.revision" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.review.revision') }}</span>
          <span class="obj-meta-value">{{ review.revision }}</span>
        </span>
        <span v-if="review?.reviewDate" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.review.reviewDate') }}</span>
          <span class="obj-meta-value">{{ review.reviewDate }}</span>
        </span>
        <span v-if="review" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('project.review.conclusion') }}</span>
          <span class="obj-meta-value">{{ conclusionLabel(String(review.conclusion)) }}</span>
        </span>
      </template>
    </ObjectPageHeader>

    <div v-if="review" class="bs-page-card review-card">
      <el-descriptions :column="3" border size="small">
        <el-descriptions-item :label="t('project.projectNo')">{{ review.projectNo || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.review.roundNo')">{{ review.roundNo }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.review.revision')">{{ review.revision || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.review.name')">{{ review.title || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.review.wbsCode')">{{ review.wbsCode || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.review.reviewDate')">
          {{ review.reviewDate || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.review.conclusion')">
          {{ conclusionLabel(String(review.conclusion)) }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('common.form.status')">
          <el-tag size="small" effect="light" round :type="review.status === 'closed' ? 'success' : 'info'">
            {{ review.statusText || review.status }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.review.itemCount')">
          {{ review.itemCount }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.review.participants')" :span="3">
          {{ review.participants || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.review.customerParticipants')">
          {{ review.customerParticipants || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.review.internalParticipants')" :span="2">
          {{ (review.internalParticipantNames || []).join(t('common.format.listSep')) || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.review.attachmentsLabel')" :span="3">
          <template v-if="(review.attachments || []).length">
            <div v-for="a in review.attachments || []" :key="a.id" class="detail-att-row">
              <el-button link type="primary" @click="downloadReviewAttachment(a.id, a.name)">{{ a.name }}</el-button>
            </div>
          </template>
          <span v-else>-</span>
        </el-descriptions-item>
        <el-descriptions-item v-if="review.status === 'closed'" :label="t('project.review.closedAt')">
          {{ review.closedAt || '-' }}
        </el-descriptions-item>
        <el-descriptions-item v-if="review.status === 'closed'" :label="t('project.review.closedByName')">
          {{ review.closedByName || '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('common.form.remark')" :span="3">
          {{ review.remark || '-' }}
        </el-descriptions-item>
      </el-descriptions>
    </div>

    <div v-if="review" class="bs-page-card review-actions">
      <TransitionBar :items="transitions" :loading="acting" @select="onTransition" />
      <el-empty v-if="!transitions.length" :description="t('project.review.noTransition')" :image-size="60" />
    </div>

    <div v-if="review" class="bs-page-card review-items-card">
      <ReviewItemTable
        :review-id="review.id"
        :items="items"
        :readonly="readonly"
        @changed="load"
      />
    </div>

    <div v-if="review && review.status === 'open'" v-permission="'project:review:delete'" class="bs-page-card danger-card">
      <DangerZone
        :title="`${review.projectNo || review.title} r${review.roundNo}`"
        :remove="() => deleteReview(review!.id)"
        @done="router.push('/project/reviews')"
      />
    </div>
  </div>
</template>

<style scoped>
.danger-card {
  margin-top: var(--bs-space-3);
}

.review-card,
.review-actions {
  margin-bottom: var(--bs-space-3);
}

.review-actions {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.detail-att-row {
  line-height: 1.6;
}
</style>
