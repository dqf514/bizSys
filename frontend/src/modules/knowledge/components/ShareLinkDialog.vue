<script setup lang="ts">
/**
 * 外部分享链接弹窗。
 *
 * 纯视图：状态与 `createKnowledgeLink` 调用在 `useShareLink` 里。
 */
import { useI18n } from 'vue-i18n'
import type { DriveRow } from '@/modules/knowledge/types'

defineOptions({ name: 'ShareLinkDialog' })

const props = defineProps<{
  visible: boolean
  target: DriveRow | null
  perm: 'read' | 'upload' | 'edit'
  expireDays: number | undefined
  requirePhone: boolean
  result: string
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'update:perm', v: 'read' | 'upload' | 'edit'): void
  (e: 'update:expireDays', v: number | undefined): void
  (e: 'update:requirePhone', v: boolean): void
  (e: 'submit'): void
  (e: 'copy'): void
}>()

const { t } = useI18n()

function onPermChange(v: unknown) {
  emit('update:perm', v as 'read' | 'upload' | 'edit')
}

function onExpireDaysChange(v: number | undefined) {
  emit('update:expireDays', v)
}

function onRequirePhoneChange(v: boolean | string | number) {
  emit('update:requirePhone', v as boolean)
}
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    :title="t('knowledge.link.create')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <el-form label-position="top">
      <el-form-item :label="t('knowledge.link.resourceType')">
        <el-input :model-value="props.target?.name" disabled />
      </el-form-item>
      <el-form-item :label="t('knowledge.link.perm')">
        <el-select :model-value="props.perm" style="width: 100%" @update:model-value="onPermChange">
          <el-option :label="t('knowledge.link.permRead')" value="read" />
          <el-option :label="t('knowledge.link.permUpload')" value="upload" />
          <el-option :label="t('knowledge.link.permEdit')" value="edit" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('knowledge.link.expireDays')">
        <el-input-number
          :model-value="props.expireDays"
          :min="0"
          :max="365"
          @update:model-value="onExpireDaysChange"
        />
      </el-form-item>
      <el-form-item :label="t('knowledge.link.requirePhone')">
        <el-switch
          :model-value="props.requirePhone"
          @update:model-value="onRequirePhoneChange"
        />
      </el-form-item>
      <el-form-item v-if="props.result" :label="t('knowledge.link.token')">
        <el-input :model-value="props.result" readonly>
          <template #append>
            <el-button @click="emit('copy')">{{ t('knowledge.link.copy') }}</el-button>
          </template>
        </el-input>
      </el-form-item>
    </el-form>
    <template #footer>
      <div class="dialog-footer">
        <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="emit('submit')">{{ t('common.action.submit') }}</el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--bs-space-2);
}
</style>
