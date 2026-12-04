import { computed, ref, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { uploadKnowledgeDocument, uploadKnowledgeDocuments } from '@/api/knowledge'
import type { KnowledgeSpace } from '@/api/types'
import type { DriveOption } from '../types'

/**
 * 文档上传（单个 / 批量）的状态与提交逻辑。
 *
 * 弹窗本身是纯视图（`UploadDialog.vue`），这里持有表单状态并在提交后回调 `reload`
 * 让父组件重新拉取目录。multipart 字段一律 snake_case（`space_id` / `folder_id` /
 * `category_id`），这是本仓惯例。
 */
export function useDocumentUpload(options: {
  spaces: Ref<KnowledgeSpace[]>
  spaceId: Ref<number | null>
  folderId: Ref<number | null>
  categoryId: Ref<number | null>
  reload: () => unknown
}) {
  const { t } = useI18n()

  const uploadVisible = ref(false)
  const uploadMode = ref<'single' | 'batch'>('single')
  const uploadFile = ref<File | null>(null)
  const uploadFiles = ref<File[]>([])
  const uploadTitle = ref('')
  const uploadSpaceId = ref<number | null>(null)
  const uploadFolderId = ref<number | null>(null)
  const uploadCategoryId = ref<number | null>(null)
  const uploading = ref(false)

  const spaceOptions = computed<DriveOption[]>(() =>
    options.spaces.value.map((s) => ({ label: s.name, value: s.id })),
  )

  function openUpload(mode: 'single' | 'batch') {
    uploadMode.value = mode
    uploadFile.value = null
    uploadFiles.value = []
    uploadTitle.value = ''
    uploadSpaceId.value = options.spaceId.value ?? options.spaces.value[0]?.id ?? null
    uploadFolderId.value = options.folderId.value
    uploadCategoryId.value = options.categoryId.value
    uploadVisible.value = true
  }

  function onSingleChange(file: { raw?: File }) {
    uploadFile.value = file.raw ?? null
    if (!uploadTitle.value && file.raw) uploadTitle.value = file.raw.name.replace(/\.[^.]+$/, '')
  }

  function onBatchChange(file: { raw?: File }) {
    if (file.raw && !uploadFiles.value.includes(file.raw)) uploadFiles.value.push(file.raw)
  }

  async function submitUpload() {
    const sid = uploadSpaceId.value
    if (!sid) {
      ElMessage.warning(t('knowledge.doc.selectSpace'))
      return
    }
    uploading.value = true
    try {
      if (uploadMode.value === 'single') {
        if (!uploadFile.value) {
          ElMessage.warning(t('knowledge.doc.selectTarget'))
          return
        }
        const fd = new FormData()
        fd.append('file', uploadFile.value)
        fd.append('title', uploadTitle.value || uploadFile.value.name)
        fd.append('space_id', String(sid))
        if (uploadFolderId.value) fd.append('folder_id', String(uploadFolderId.value))
        if (uploadCategoryId.value) fd.append('category_id', String(uploadCategoryId.value))
        await uploadKnowledgeDocument(fd)
        ElMessage.success(
          t('knowledge.doc.uploadSuccess', { name: uploadTitle.value || uploadFile.value.name }),
        )
      } else {
        if (!uploadFiles.value.length) {
          ElMessage.warning(t('knowledge.doc.selectTarget'))
          return
        }
        const fd = new FormData()
        for (const f of uploadFiles.value) fd.append('files', f)
        fd.append('space_id', String(sid))
        if (uploadFolderId.value) fd.append('folder_id', String(uploadFolderId.value))
        if (uploadCategoryId.value) fd.append('category_id', String(uploadCategoryId.value))
        const res = await uploadKnowledgeDocuments(fd)
        ElMessage.success(t('knowledge.doc.batchDone', { success: res.success, total: res.total }))
        const failed = res.items.filter((i) => !i.ok).map((i) => i.name)
        if (failed.length)
          ElMessage.warning(
            t('knowledge.doc.batchFailed', { names: failed.join(t('common.format.listSep')) }),
          )
      }
      uploadVisible.value = false
      await options.reload()
    } catch {
      /* http 层已提示 */
    } finally {
      uploading.value = false
    }
  }

  return {
    uploadVisible,
    uploadMode,
    uploadFile,
    uploadFiles,
    uploadTitle,
    uploadSpaceId,
    uploadFolderId,
    uploadCategoryId,
    uploading,
    spaceOptions,
    openUpload,
    onSingleChange,
    onBatchChange,
    submitUpload,
  }
}
