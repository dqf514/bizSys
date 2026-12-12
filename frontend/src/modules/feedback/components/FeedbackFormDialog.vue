<script setup lang="ts">
/**
 * 反馈提交 / 编辑弹窗。
 *
 * 提交时自动带上**所在页面路径与完整 URL、模块名、浏览器 UA**，开发者复现问题时不用再追问
 * 「你是在哪个页面点的」。模块名取当前路由的菜单标题（`meta.titleKey`）；从反馈列表页本身
 * 发起时不填（那个标题没有信息量）。
 */
import { reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  createFeedback,
  updateFeedback,
  type FeedbackAttachment,
  type FeedbackCategory,
  type FeedbackItem,
} from '@/api/feedback'
import ScreenshotUploader from './ScreenshotUploader.vue'
import { useFeedbackLabels } from '../composables/useFeedbackLabels'

const props = withDefaults(
  defineProps<{ visible: boolean; mode?: 'create' | 'edit'; target?: FeedbackItem | null }>(),
  { mode: 'create', target: null },
)

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved', item: FeedbackItem): void
}>()

const { t } = useI18n()
const route = useRoute()
const { categoryOptions } = useFeedbackLabels()

const form = reactive({
  category: 'bug' as FeedbackCategory,
  title: '',
  content: '',
  moduleName: '',
  pagePath: '',
  pageUrl: '',
  isPublic: true,
})
const attachments = ref<FeedbackAttachment[]>([])
const busy = ref(false)
const uploading = ref(false)

function prefillFromRoute() {
  form.pagePath = ''
  form.pageUrl = ''
  form.moduleName = ''
  if (route.path.startsWith('/feedback')) return
  form.pagePath = route.path
  form.pageUrl = window.location.href
  const key = route.meta?.titleKey
  if (typeof key === 'string' && key) form.moduleName = t(key)
}

watch(
  () => props.visible,
  (open) => {
    if (!open) return
    attachments.value = []
    if (props.mode === 'edit' && props.target) {
      form.category = props.target.category
      form.title = props.target.title
      form.content = props.target.content
      form.moduleName = props.target.moduleName
      form.pagePath = props.target.pagePath
      form.pageUrl = props.target.pageUrl
      form.isPublic = props.target.isPublic
    } else {
      form.category = 'bug'
      form.title = ''
      form.content = ''
      form.isPublic = true
      prefillFromRoute()
    }
  },
  { immediate: true },
)

function close() {
  emit('update:visible', false)
}

async function submit() {
  if (uploading.value) {
    ElMessage.warning(t('feedback.form.uploading'))
    return
  }
  if (!form.title.trim()) {
    ElMessage.warning(t('feedback.form.needTitle'))
    return
  }
  if (!form.content.trim()) {
    ElMessage.warning(t('feedback.form.needContent'))
    return
  }
  busy.value = true
  try {
    const payload = {
      category: form.category,
      title: form.title.trim(),
      content: form.content.trim(),
      moduleName: form.moduleName.trim(),
      pagePath: form.pagePath,
      pageUrl: form.pageUrl,
      isPublic: form.isPublic,
      attachmentIds: attachments.value.map((a) => a.id),
    }
    const item =
      props.mode === 'edit' && props.target
        ? await updateFeedback(props.target.id, payload)
        : await createFeedback({ ...payload, userAgent: navigator.userAgent })
    ElMessage.success(
      props.mode === 'edit' ? t('common.message.saveSuccess') : t('feedback.form.submitted', { caseNo: item.caseNo }),
    )
    emit('saved', item)
    close()
  } catch {
    /* http 层已提示 */
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    :title="t('feedback.form.dialogTitle')"
    width="var(--bs-layout-dialog-md)"
    append-to-body
    destroy-on-close
    @update:model-value="emit('update:visible', $event)"
  >
    <el-form label-position="top" class="fb-form" @submit.prevent>
      <el-form-item :label="t('feedback.form.category')">
        <el-radio-group v-model="form.category">
          <el-radio-button v-for="opt in categoryOptions" :key="opt.value" :value="opt.value">
            {{ opt.label }}
          </el-radio-button>
        </el-radio-group>
      </el-form-item>

      <el-form-item :label="t('feedback.form.title')" required>
        <el-input
          v-model="form.title"
          maxlength="200"
          show-word-limit
          :placeholder="t('feedback.form.titlePlaceholder')"
        />
      </el-form-item>

      <el-form-item :label="t('feedback.form.content')" required>
        <el-input
          v-model="form.content"
          type="textarea"
          :rows="6"
          maxlength="20000"
          :placeholder="t('feedback.form.contentPlaceholder')"
        />
      </el-form-item>

      <el-form-item :label="t('feedback.form.module')">
        <el-input v-model="form.moduleName" maxlength="64" :placeholder="t('feedback.form.modulePlaceholder')" />
      </el-form-item>

      <el-form-item :label="t('feedback.form.screenshots')">
        <ScreenshotUploader v-model="attachments" @busy="uploading = $event" />
      </el-form-item>

      <el-form-item>
        <el-switch v-model="form.isPublic" :active-text="t('feedback.form.isPublic')" />
        <span class="fb-form-tip">{{ t('feedback.form.isPublicTip') }}</span>
      </el-form-item>
    </el-form>

    <template #footer>
      <el-button @click="close">{{ t('feedback.form.cancel') }}</el-button>
      <el-button type="primary" :loading="busy" :disabled="uploading" @click="submit">
        {{ t('feedback.form.submit') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.fb-form-tip {
  margin-left: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
