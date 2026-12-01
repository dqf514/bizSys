<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import {
  approveTask,
  rejectTask,
  transferTask,
  addSignTask,
  withdrawInstance,
} from '@/api/approval'
import { userOptions as fetchUserOptions } from '@/api/admin'
import SignaturePad from '@/components/common/SignaturePad.vue'
import type { ApprovalTask } from '@/api/types'

const props = withDefaults(
  defineProps<{
    task: ApprovalTask
    canAct?: boolean
    canWithdraw?: boolean
    formData?: Record<string, unknown>
    validateForm?: () => Promise<boolean>
  }>(),
  {
    // Boolean props 未传值时默认为 false —— 这里必须显式给 true，
    // 否则调用方漏传 can-act 时审批按钮整块不渲染。
    canAct: true,
  },
)

const emit = defineEmits<{
  (e: 'done'): void
}>()

const { t } = useI18n()
const comment = ref('')
const signature = ref('')
const loading = ref(false)
const transferVisible = ref(false)
const addSignVisible = ref(false)
const targetUserId = ref<number | null>(null)
const userOptions = ref<{ id: number; name: string }[]>([])

const canAct = computed(() => props.canAct !== false)

/** E1：流程通用选项 —— 意见必填 / 意见需签名 / 允许加签 */
const isExecutor = computed(() => props.task.nodeType === 'executor')
const commentRequired = computed(
  () =>
    props.task.commentRequired === true ||
    (isExecutor.value && props.task.executorCommentRequired === true),
)
const commentSignRequired = computed(
  () => props.task.commentSignRequired === true && !isExecutor.value,
)
const allowAddSign = computed(() => props.task.allowAddSign !== false)
const allowTransfer = computed(() => props.task.allowTransfer !== false)
const rejectCommentRequired = computed(() => props.task.commentRejectRequired !== false)

async function loadUsers() {
  if (userOptions.value.length) return
  try {
    // 轻量选人端点（登录可用）：非管理员审批人也能转办/加签
    const data = await fetchUserOptions()
    userOptions.value = (data ?? []).map((u) => ({ id: u.id, name: u.label }))
  } catch {
    userOptions.value = []
  }
}

async function act(kind: 'agree' | 'reject') {
  if (props.validateForm && !(await props.validateForm())) return
  if (kind === 'reject' && rejectCommentRequired.value && !comment.value.trim()) {
    ElMessage.warning(t('approval.approval.commentRequired'))
    return
  }
  if (kind === 'agree' && commentRequired.value && !comment.value.trim()) {
    ElMessage.warning(t('approval.approval.commentRequired'))
    return
  }
  if (commentSignRequired.value && !signature.value) {
    ElMessage.warning(t('approval.approval.commentSignRequired'))
    return
  }
  loading.value = true
  try {
    if (kind === 'agree') await approveTask(props.task.id, comment.value, signature.value, props.formData)
    else await rejectTask(props.task.id, comment.value, signature.value)
    ElMessage.success(t('common.message.submitSuccess'))
    comment.value = ''
    signature.value = ''
    emit('done')
  } catch {
    /* http notifies */
  } finally {
    loading.value = false
  }
}

async function doTransfer() {
  if (!targetUserId.value) return
  if (!comment.value.trim()) {
    ElMessage.warning(t('approval.approval.commentRequired'))
    return
  }
  loading.value = true
  try {
    await transferTask(props.task.id, targetUserId.value, comment.value)
    ElMessage.success(t('common.message.submitSuccess'))
    transferVisible.value = false
    comment.value = ''
    emit('done')
  } catch {
    /* http notifies */
  } finally {
    loading.value = false
  }
}

async function doAddSign() {
  if (!targetUserId.value) return
  if (!comment.value.trim()) {
    ElMessage.warning(t('approval.approval.commentRequired'))
    return
  }
  loading.value = true
  try {
    await addSignTask(props.task.id, targetUserId.value, comment.value)
    ElMessage.success(t('common.message.submitSuccess'))
    addSignVisible.value = false
    comment.value = ''
    emit('done')
  } catch {
    /* http notifies */
  } finally {
    loading.value = false
  }
}

async function doWithdraw() {
  try {
    await ElMessageBox.confirm(t('approval.approval.withdrawConfirm'), t('common.action.confirm'), {
      type: 'warning',
    })
  } catch {
    return
  }
  loading.value = true
  try {
    await withdrawInstance(props.task.instanceId)
    ElMessage.success(t('common.message.submitSuccess'))
    emit('done')
  } catch {
    /* http notifies */
  } finally {
    loading.value = false
  }
}

async function openTransfer() {
  await loadUsers()
  targetUserId.value = null
  transferVisible.value = true
}

async function openAddSign() {
  await loadUsers()
  targetUserId.value = null
  addSignVisible.value = true
}

/** AI 审批助手引用意见草稿：填入意见框供人工修改后提交 */
function setComment(text: string) {
  comment.value = text
}

defineExpose({ setComment })
</script>

<template>
  <div class="approval-actionbar">
    <el-input
      v-model="comment"
      type="textarea"
      :rows="2"
      :placeholder="t('approval.approval.commentPlaceholder')"
      class="comment-input"
    />
    <!-- E1：流程配置「审批意见需签名」时展示手写签名板 -->
    <div v-if="commentSignRequired" class="sign-box">
      <div class="sign-label">{{ t('approval.approval.commentSignRequired') }}</div>
      <SignaturePad v-model="signature" :height="160" />
    </div>
    <div class="action-btns">
      <template v-if="canAct">
        <el-button type="primary" :loading="loading" @click="act('agree')">
          {{ t('approval.approval.agree') }}
        </el-button>
        <el-button type="danger" :loading="loading" @click="act('reject')">
          {{ t('approval.approval.reject') }}
        </el-button>
        <el-button v-if="allowTransfer" @click="openTransfer">{{ t('approval.approval.transfer') }}</el-button>
        <el-button v-if="allowAddSign" @click="openAddSign">
          {{ t('approval.approval.addSign') }}
        </el-button>
      </template>
      <el-button v-if="props.canWithdraw" :loading="loading" @click="doWithdraw">
        {{ t('approval.approval.withdraw') }}
      </el-button>
    </div>

    <el-dialog v-model="transferVisible" :title="t('approval.approval.transferTo')" width="var(--bs-layout-dialog-xs)" append-to-body>
      <el-select v-model="targetUserId" :placeholder="t('approval.approval.selectUser')" filterable style="width: 100%">
        <el-option v-for="u in userOptions" :key="u.id" :label="u.name" :value="u.id" />
      </el-select>
      <template #footer>
        <el-button @click="transferVisible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="loading" @click="doTransfer">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="addSignVisible" :title="t('approval.approval.addSignTo')" width="var(--bs-layout-dialog-xs)" append-to-body>
      <el-select v-model="targetUserId" :placeholder="t('approval.approval.selectUser')" filterable style="width: 100%">
        <el-option v-for="u in userOptions" :key="u.id" :label="u.name" :value="u.id" />
      </el-select>
      <template #footer>
        <el-button @click="addSignVisible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="loading" @click="doAddSign">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.approval-actionbar {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.action-btns {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

/* 窄屏：按钮改 2×2 网格，避免横向滚动与误触 */
@media (max-width: 767px) {
  .approval-actionbar {
    /* 操作区吸底：抽屉里滚动时按钮始终可点（现场审批常见「单手操作」） */
    padding-bottom: env(safe-area-inset-bottom);
  }

  .action-btns {
    position: sticky;
    bottom: 0;
    z-index: 5;
    padding: var(--bs-space-2) 0;
    background: var(--bs-color-bg-surface);
    box-shadow: 0 -1px 0 var(--bs-color-border-subtle);
  }

  .action-btns {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: var(--bs-space-2);
  }

  .action-btns :deep(.el-button) {
    width: 100%;
    margin-left: 0;
  }
}
</style>
