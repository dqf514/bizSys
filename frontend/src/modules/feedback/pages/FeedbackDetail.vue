<script setup lang="ts">
/**
 * 反馈详情（B13）：内容 + 截图 + 处理轨迹 + 受理定级 + 答复。
 *
 * 能力完全按后端下发渲染：`canTriage` / `canReplyAsDev` / `canViewInternal`。
 * 打开详情时后端已为开发者写已读回执（非开发者不写、不算「已受理」）。
 */
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import ObjectPageHeader from '@/components/common/ObjectPageHeader.vue'
import { useIsMobile } from '@/composables/useIsMobile'
import { useAuthStore } from '@/stores/auth'
import { useDangerDelete } from '@/composables/useDangerDelete'
import {
  confirmFeedback,
  deleteFeedback,
  deleteFeedbackReply,
  getFeedback,
  reopenFeedback,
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
const danger = useDangerDelete()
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
const canConfirm = computed(
  () => isOwner.value && !!detail.value && (detail.value.canConfirm ?? detail.value.status === 'resolved'),
)
const canReopen = computed(
  () =>
    isOwner.value &&
    !!detail.value &&
    (detail.value.canReopen ?? ['resolved', 'closed'].includes(detail.value.status)),
)

/* ---------------- 提交人验证 / 复议（0.56.0 CI 闭环） ---------------- */

const verifyDialog = reactive({
  visible: false,
  mode: 'confirm' as 'confirm' | 'reopen',
  content: '',
  saving: false,
})

function openVerify(mode: 'confirm' | 'reopen') {
  verifyDialog.mode = mode
  verifyDialog.content = ''
  verifyDialog.visible = true
}

async function submitVerify() {
  const d = detail.value
  if (!d) return
  const text = verifyDialog.content.trim()
  if (verifyDialog.mode === 'reopen' && !text) {
    ElMessage.warning(t('feedback.verify.appealRequired'))
    return
  }
  verifyDialog.saving = true
  try {
    const res =
      verifyDialog.mode === 'confirm'
        ? await confirmFeedback(d.id, text)
        : await reopenFeedback(d.id, text)
    patch(res.feedback)
    const cur = detail.value
    if (cur) cur.replies = [...cur.replies, res.reply]
    ElMessage.success(
      t(verifyDialog.mode === 'confirm' ? 'feedback.verify.confirmSuccess' : 'feedback.verify.appealSuccess'),
    )
    verifyDialog.visible = false
  } catch {
    /* http 层已提示 */
  } finally {
    verifyDialog.saving = false
  }
}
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

function onDelete() {
  const d = detail.value
  if (!d) return
  // 0.53.0：删除先进影响评估弹窗，确认后进回收站
  void danger.request({
    title: d.caseNo,
    remove: () => deleteFeedback(d.id),
    onDone: () => {
      void router.replace('/feedback')
    },
  })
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
    <ObjectPageHeader
      :title="detail?.title || t('feedback.detail.title')"
      back-to="/feedback"
    >
      <template #status>
        <el-tag v-if="detail" size="small" effect="light" round :type="statusTagType(detail.status)">
          {{ statusLabel(detail.status) }}
        </el-tag>
      </template>
      <template #meta>
        <span v-if="detail" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('feedback.list.caseNo') }}</span>
          <span class="obj-meta-value">{{ detail.caseNo }}</span>
        </span>
        <span v-if="detail?.reporterName" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('feedback.detail.reporter') }}</span>
          <span class="obj-meta-value">{{ detail.reporterName }}</span>
        </span>
        <span v-if="detail?.reporterDept" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('feedback.detail.dept') }}</span>
          <span class="obj-meta-value">{{ detail.reporterDept }}</span>
        </span>
        <span v-if="detail?.createTime" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('feedback.list.createTime') }}</span>
          <span class="obj-meta-value">{{ detail.createTime }}</span>
        </span>
      </template>
      <template #actions>
        <el-button v-if="detail" :type="detail.voted ? 'primary' : 'default'" plain @click="onVote">
          {{ detail.voted ? t('feedback.detail.voted') : t('feedback.detail.vote') }}
          <span v-if="detail.voteCount" class="fb-vote-count">
            {{ t('feedback.detail.voteCount', { n: detail.voteCount }) }}
          </span>
        </el-button>
        <el-button
          v-if="detail && detail.status === 'closed' && canReopen"
          type="warning"
          plain
          @click="openVerify('reopen')"
        >
          {{ t('feedback.verify.appeal') }}
        </el-button>
        <el-button v-if="canEdit" @click="editVisible = true">{{ t('common.action.edit') }}</el-button>
        <el-button v-if="canDelete" type="danger" plain @click="onDelete">
          {{ t('feedback.detail.delete') }}
        </el-button>
      </template>
    </ObjectPageHeader>

    <el-empty v-if="notFound" :description="t('feedback.detail.notFound')" />

    <div v-else-if="detail" class="fb-detail" :class="{ 'fb-detail--stack': isMobile }">
      <!-- 左：内容 + 处理轨迹 -->
      <div class="fb-detail-main">
        <el-card shadow="never">
          <!-- 标题 / 状态 / 关键事实已上移至对象页头；卡片内只留分类与标签徽标 -->
          <div class="fb-badges">
            <el-tag size="small" :type="categoryTagType(detail.category)">
              {{ categoryLabel(detail.category) }}
            </el-tag>
            <el-tag v-if="detail.severity" size="small" :type="severityTagType(detail.severity)">
              {{ severityLabel(detail.severity) }}
            </el-tag>
            <el-tag v-if="!detail.isPublic" size="small" type="info">{{ t('feedback.list.private') }}</el-tag>
            <el-tag v-for="tag in tagList" :key="tag" size="small" type="info" effect="plain">{{ tag }}</el-tag>
          </div>

          <div class="fb-content">{{ detail.content }}</div>

          <div v-if="detail.attachments.length" class="fb-section">
            <div class="fb-section-title">{{ t('feedback.detail.screenshots') }}</div>
            <ScreenshotGallery :items="detail.attachments" />
          </div>
        </el-card>

        <el-card v-if="detail.status === 'resolved' && isOwner && canConfirm" shadow="never" class="fb-verify-card">
          <div class="fb-verify-title">{{ t('feedback.verify.waitingTitle') }}</div>
          <p class="fb-verify-hint">{{ t('feedback.verify.waitingHint') }}</p>
          <div class="fb-verify-actions">
            <el-button type="success" @click="openVerify('confirm')">{{ t('feedback.verify.confirm') }}</el-button>
            <el-button type="warning" plain @click="openVerify('reopen')">{{ t('feedback.verify.appeal') }}</el-button>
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

        <ReplyEditor
          v-if="canReply"
          :feedback="detail"
          :can-reply-as-dev="detail.canReplyAsDev"
          :can-view-internal="detail.canViewInternal"
          @posted="onReplyPosted"
        />
      </div>

      <!-- 右：环境信息 + 受理 -->
      <div class="fb-detail-side">
        <el-card shadow="never">
          <el-descriptions :column="1" size="small" border label-width="96px">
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
      </div>
    </div>

    <el-dialog
      v-model="verifyDialog.visible"
      :title="verifyDialog.mode === 'confirm' ? t('feedback.verify.confirmTitle') : t('feedback.verify.appealTitle')"
      width="var(--bs-layout-dialog-sm)"
      append-to-body
    >
      <el-form label-position="top" @submit.prevent>
        <el-form-item
          :label="verifyDialog.mode === 'confirm' ? t('feedback.verify.confirmLabel') : t('feedback.verify.appealLabel')"
          :required="verifyDialog.mode === 'reopen'"
        >
          <el-input
            v-model="verifyDialog.content"
            type="textarea"
            :rows="3"
            maxlength="2000"
            :placeholder="
              verifyDialog.mode === 'confirm'
                ? t('feedback.verify.confirmPlaceholder')
                : t('feedback.verify.appealPlaceholder')
            "
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="verifyDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="verifyDialog.saving" @click="submitVerify">
          {{ t('common.action.confirm') }}
        </el-button>
      </template>
    </el-dialog>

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
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.fb-detail-side :deep(.el-descriptions__table) {
  table-layout: fixed;
  width: 100%;
}

.fb-detail-side :deep(.el-descriptions__label) {
  width: 96px;
  white-space: nowrap;
  vertical-align: top;
}

.fb-detail-side :deep(.el-descriptions__content) {
  min-width: 0;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.fb-detail--stack .fb-detail-side {
  flex: 1 1 auto;
}

.fb-badges {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1);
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
.fb-verify-card {
  border-left: 3px solid var(--bs-color-semantic-warning);
}

.fb-verify-title {
  font-weight: 600;
  margin-bottom: var(--bs-space-1);
}

.fb-verify-hint {
  margin: 0 0 var(--bs-space-3);
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.fb-verify-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}
</style>
