import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { createKnowledgeLink } from '@/api/knowledge'
import type { DriveRow } from '../types'

/**
 * 外部分享链接的状态与提交逻辑。
 *
 * 目标既可以是文件夹也可以是文档（`DriveRow.kind`），因此 `resourceType` /
 * `resourceId` 由行模型推导；弹窗本身是纯视图（`ShareLinkDialog.vue`）。
 */
export function useShareLink(options: { reload: () => unknown }) {
  const { t } = useI18n()

  const linkVisible = ref(false)
  const linkTarget = ref<DriveRow | null>(null)
  const linkPerm = ref<'read' | 'upload' | 'edit'>('read')
  // el-input-number 清空时发 undefined，这里保留同样的宽度（不收窄成 number）
  const linkExpireDays = ref<number | undefined>(7)
  const linkRequirePhone = ref(true)
  const linkResult = ref('')

  function openLinkDialog(row: DriveRow) {
    linkTarget.value = row
    linkPerm.value = 'read'
    linkExpireDays.value = 7
    linkRequirePhone.value = true
    linkResult.value = ''
    linkVisible.value = true
  }

  async function submitLink() {
    const row = linkTarget.value
    if (!row) return
    const res = await createKnowledgeLink({
      resourceType: row.kind === 'folder' ? 'folder' : 'document',
      resourceId: row.kind === 'folder' ? row.folder!.id : row.document!.id,
      perm: linkPerm.value,
      requirePhone: linkRequirePhone.value ? 1 : 0,
      expireDays: linkExpireDays.value as number,
    })
    linkResult.value = `${window.location.origin}/knowledge/share/${res.token}`
    ElMessage.success(t('knowledge.link.created'))
    await options.reload()
  }

  async function copyLink() {
    if (!linkResult.value) return
    try {
      await navigator.clipboard.writeText(linkResult.value)
      ElMessage.success(t('knowledge.link.copied'))
    } catch {
      ElMessage.warning(t('knowledge.link.copied'))
    }
  }

  return {
    linkVisible,
    linkTarget,
    linkPerm,
    linkExpireDays,
    linkRequirePhone,
    linkResult,
    openLinkDialog,
    submitLink,
    copyLink,
  }
}
