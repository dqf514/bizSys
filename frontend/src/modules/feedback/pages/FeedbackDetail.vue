<script setup lang="ts">
/**
 * 反馈详情（B13）：内容 + 截图 + 处理轨迹 + 受理定级 + 答复。
 *
 * 能力完全按后端下发渲染：`canTriage` / `canReplyAsDev` / `canViewInternal`。
 * 打开详情时后端已为开发者写已读回执（非开发者不写、不算「已受理」）。
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/common/PageHeader.vue'
import BackButton from '@/components/common/BackButton.vue'
import { useIsMobile } from '@/composables/useIsMobile'
import { useAuthStore } from '@/stores/auth'
import {
  deleteFeedback,
  deleteFeedbackReply,
  getFeedback,
  toggleFeedbackVote,
  type FeedbackDetail as FeedbackDetailDto,
  type FeedbackItem,
  type FeedbackReply,
} from '@/api/feedback'
import ScreenshotGallery from '../components/ScreenshotGallery.vue'
import TriagePanel from '../components/TriagePanel.vue'
import ReplyEditor from '../components/ReplyEditor.vue'
import FeedbackFormDialog from '../components/FeedbackFormDialog.vue'
import { useFeedbackLabels } from '../composables/useFeedbackLabels'

defineOptions({ name: 'FeedbackDetail' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const { isMobile } = useIsMobile()
const {
  categoryLabel,
  severityLabel,
  statusLabel,
  replyKindLabel,
  categoryTagType,
  severityTagType,
  statusTagType,
  replyKindTagType,
} = useFeedbackLabels()

const loading = ref(false)
const notFound = ref(false)
const detail = ref<FeedbackDetailDto | null>(null)
const editVisible = ref(false)

const fid = computed(() => Number(route.params.id))

const isOwner = computed(() => !!detail.value && detail.value.reporterId === auth.user?.id)
const canDelete = computed(
  () =>
    !!detail.value &&
    (auth.hasPerm('feedback:item:delete') ||
      (isOwner.value && (detail.value.status === 'open' || detail.value.status === 'in_progress'))),
)
const canEdit = computed(
  () => isOwner.value && (detail.value?.status === 'open' || detail.value?.status === 'in_progress'),
)
const canReply = computed(() => isOwner.value || !!detail.value?.canReplyAsDev)
const canDeleteReply = computed(() => !!detail.value?.canTriage)

async function load() {
  if (!Number.isFinite(fid.value)) {
    notFound.value = true
    return
  }
  loading.value = true
  notFound.value = false
  try {
    detail.value = await getFeedback(fid.value)
  } catch {
    /* http 层已提示（66001 不存在 / 66003 无权查看） */
    detail.value = null
    notFound.value = true
  } finally {
    loading.value = false
  }
}

watch(fid, () => void load(), { immediate: true })

/** 把后端回写的单据字段合并回详情，保留附件 / 轨迹 / 能力位 */
function patch(item: FeedbackItem) {
  if (!detail.value) return
  Object.assign(detail.value, item)
}

async function onVote() {
  if (!detail.value) return
  try {
    const res = await toggleFeedbackVote(detail.value.id)
    detail.value.voted = res.voted
    detail.value.voteCount = res.voteCount
  } catch {
    /* http 层已提示 */
  }
}

async function onDelete() {
  if (!detail.value) return
  try {
    await ElMessageBox.confirm(t('feedback.detail.deleteConfirm'), t('common.action.delete'), {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await deleteFeedback(detail.value.id)
    ElMessage.success(t('feedback.detail.deleted'))
    void router.replace('/feedback')
  } catch {
    /* http 层已提示（含 66002 已进入处理流程） */
  }
}

function onReplyPosted(payload: { reply: FeedbackReply; feedback: FeedbackItem }) {
  if (!detail.value) return
  patch(payload.feedback)
  detail.value.replies = [...detail.value.replies, payload.reply]
}

/** 编辑会追加截图，所以整单重拉一次（`patch` 只合并单据字段） */
function onEdited() {
  void load()
}

async function onDeleteReply(row: FeedbackReply) {
  try {
    await ElMessageBox.confirm(t('feedback.reply.deleteConfirm'), t('common.action.delete'), {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await deleteFeedbackReply(row.id)
    if (detail.value) {
      detail.value.replies = detail.value.replies.filter((r) => r.id !== row.id)
      if (!row.isInternal) detail.value.replyCount = Math.max(0, detail.value.replyCount - 1)
    }
  } catch {
    /* http 层已提示 */
  }
}

function canRemoveReply(row: FeedbackReply): boolean {
  return row.authorId === auth.user?.id || canDeleteReply.value
}

/** 标签分隔符：半角逗号 + 全角逗号（用码点构造，源码里不出现全角字符） */
const TAG_SPLIT = new RegExp(`[,${String.fromCharCode(0xff0c)}]`)

/** 标签按逗号拆成多枚徽标 */
const tagList = computed(() =>
  (detail.value?.tags ?? '')
    .split(TAG_SPLIT)
    .map((s) => s.trim())
    .filter(Boolean),
)
</script>

<template>
  <div class="bs-page bs-page--scroll" v-loading="loading">
    <PageHeader :title="detail ? detail.caseNo : t('feedback.detail.title')">
      <template #actions>
        <el-button v-if="detail" :type="detail.voted ? 'primary' : 'default'" plain @click="onVote">
          {{ detail.voted ? t('feedback.detail.voted') : t('feedback.detail.vote') }}
          <span v-if="detail.voteCount" class="fb-vote-count">
            {{ t('feedback.detail.voteCount', { n: detail.voteCount }) }}
          </span>
        </el-button>
        <el-button v-if="canEdit" @click="editVisible = true">{{ t('common.action.edit') }}</el-button>
        <el-button v-if="canDelete" type="danger" plain @click="onDelete">
          {{ t('feedback.detail.delete') }}
        </el-button>
        <BackButton to="/feedback" />
      </template>
    </PageHeader>

    <el-empty v-if="notFound" :description="t('feedback.detail.notFound')" />

    <div v-else-if="detail" class="fb-detail" :class="{ 'fb-detail--stack': isMobile }">
      <!-- 左：内容 + 处理轨迹 -->
      <div class="fb-detail-main">
        <el-card shadow="never">
          <div class="fb-head">
            <h2 class="fb-title">{{ detail.title }}</h2>
            <div class="fb-badges">
              <el-tag size="small" :type="categoryTagType(detail.category)">
                {{ categoryLabel(detail.category) }}
              </el-tag>
              <el-tag size="small" :type="statusTagType(detail.status)">
                {{ statusLabel(detail.status) }}
              </el-tag>
              <el-tag v-if="detail.severity" size="small" :type="severityTagType(detail.severity)">
                {{ severityLabel(detail.severity) }}
              </el-tag>
              <el-tag v-if="!detail.isPublic" size="small" type="info">{{ t('feedback.list.private') }}</el-tag>
              <el-tag v-for="tag in tagList" :key="tag" size="small" type="info" effect="plain">{{ tag }}</el-tag>
            </div>
          </div>

          <div class="fb-meta-line">
            <span>{{ t('feedback.detail.reporter') }}: {{ detail.reporterName || '-' }}</span>
            <span v-if="detail.reporterDept">{{ t('feedback.detail.dept') }}: {{ detail.reporterDept }}</span>
            <span>{{ detail.createTime }}</span>
          </div>

          <div class="fb-content">{{ detail.content }}</div>

          <div v-if="detail.attachments.length" class="fb-section">
            <div class="fb-section-title">{{ t('feedback.detail.screenshots') }}</div>
            <ScreenshotGallery :items="detail.attachments" />
          </div>
        </el-card>

        <el-card shadow="never">
          <template #header>
            <span class="fb-card-title">{{ t('feedback.detail.timeline') }}</span>
          </template>

          <el-empty v-if="!detail.replies.length" :description="t('feedback.detail.noReplies')" />

          <div v-else class="fb-timeline">
            <div v-for="row in detail.replies" :key="row.id" class="fb-reply">
              <div class="fb-reply-head">
                <span class="fb-reply-author">{{ row.authorName || '-' }}</span>
                <el-tag v-if="row.isDeveloper" size="small" type="primary" effect="plain">
                  {{ t('feedback.detail.developer') }}
                </el-tag>
                <el-tag v-else size="small" type="info" effect="plain">
                  {{ t('feedback.detail.reporterBadge') }}
                </el-tag>
                <el-tag size="small" :type="replyKindTagType(row.kind)">
                  {{ replyKindLabel(row.kind) }}
                </el-tag>
                <el-tag v-if="row.isInternal" size="small" type="warning">
                  {{ t('feedback.detail.internal') }}
                </el-tag>
                <span class="fb-reply-time">{{ row.createTime }}</span>
                <el-button
                  v-if="canRemoveReply(row)"
                  link
                  type="danger"
                  size="small"
                  @click="onDeleteReply(row)"
                >
                  {{ t('common.action.delete') }}
                </el-button>
              </div>

              <div class="fb-reply-status" v-if="row.statusTo">
                {{ t('feedback.detail.statusChanged', { from: statusLabel(row.statusFrom), to: statusLabel(row.statusTo) }) }}
              </div>

              <div class="fb-reply-content">{{ row.content }}</div>

              <ScreenshotGallery v-if="row.attachments.length" :items="row.attachments" />
            </div>
          </div>
        </el-card>
      </div>

      <!-- 右：环境信息 + 受理 + 答复 -->
      <div class="fb-detail-side">
        <el-card shadow="never">
          <el-descriptions :column="1" size="small" border>
            <el-descriptions-item :label="t('feedback.detail.assignee')">
              {{ detail.assigneeName || t('feedback.detail.unassigned') }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('feedback.detail.module')">
              {{ detail.moduleName || '-' }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('feedback.detail.page')">
              {{ detail.pagePath || '-' }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('feedback.detail.appVersion')">
              {{ detail.appVersion || '-' }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('feedback.detail.clientIp')">
              {{ detail.clientIp || '-' }}
            </el-descriptions-item>
            <el-descriptions-item v-if="detail.canTriage" :label="t('feedback.detail.userAgent')">
              <span class="fb-ua">{{ detail.userAgent || '-' }}</span>
            </el-descriptions-item>
            <el-descriptions-item :label="t('feedback.detail.firstReadAt')">
              {{ detail.firstReadAt || '-' }}
            </el-descriptions-item>
            <el-descriptions-item :label="t('feedback.detail.firstReplyAt')">
              {{ detail.firstReplyAt || '-' }}
            </el-descriptions-item>
            <el-descriptions-item v-if="detail.resolvedAt" :label="t('feedback.detail.resolvedAt')">
              {{ detail.resolvedAt }}
            </el-descriptions-item>
            <el-descriptions-item v-if="detail.resolvedByName" :label="t('feedback.detail.resolvedBy')">
              {{ detail.resolvedByName }}
            </el-descriptions-item>
            <el-descriptions-item v-if="detail.duplicateOf" :label="t('feedback.detail.duplicateOf')">
              {{ detail.duplicateOf }}
            </el-descriptions-item>
          </el-descriptions>
        </el-card>

        <TriagePanel v-if="detail.canTriage" :feedback="detail" @saved="patch" />

        <ReplyEditor
          v-if="canReply"
          :feedback="detail"
          :can-reply-as-dev="detail.canReplyAsDev"
          :can-view-internal="detail.canViewInternal"
          @posted="onReplyPosted"
        />
      </div>
    </div>

    <FeedbackFormDialog
      v-model:visible="editVisible"
      mode="edit"
      :target="detail"
      @saved="onEdited"
    />
  </div>
</template>

<style scoped>
.fb-detail {
  display: flex;
  flex-direction: row;
  align-items: flex-start;
  gap: var(--bs-space-3);
}

.fb-detail--stack {
  flex-direction: column;
  align-items: stretch;
}

.fb-detail-main {
  flex: 1 1 auto;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.fb-detail-side {
  flex: 0 0 360px;
  max-width: 100%;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.fb-detail--stack .fb-detail-side {
  flex: 1 1 auto;
}

.fb-head {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.fb-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 600;
  line-height: 1.4;
}

.fb-badges {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1);
}

.fb-meta-line {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-3);
  margin-top: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.fb-content {
  margin-top: var(--bs-space-3);
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 1.7;
}

.fb-section {
  margin-top: var(--bs-space-3);
}

.fb-section-title {
  margin-bottom: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 600;
  color: var(--bs-color-fg-secondary);
}

.fb-card-title {
  font-weight: 600;
}

.fb-timeline {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.fb-reply {
  padding: var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.fb-reply-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--bs-space-1);
}

.fb-reply-author {
  font-weight: 600;
}

.fb-reply-time {
  margin-left: auto;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.fb-reply-status {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.fb-reply-content {
  margin: var(--bs-space-2) 0;
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 1.7;
}

.fb-ua {
  word-break: break-all;
  font-size: var(--bs-typography-font-size-xs);
}

.fb-vote-count {
  margin-left: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
