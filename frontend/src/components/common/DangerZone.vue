<script setup lang="ts">
/**
 * 危险操作区（0.53.0）—— **删除的唯一入口形态**，放在详情 / 查看页面里。
 *
 * 列表行操作不再放删除：误删是「点错一下」的事，而删除要「先看影响、再确认」。
 * 用法：
 *
 * ```vue
 * <DangerZone
 *   :title="row.name"
 *   :remove="() => api.remove(row.id)"
 *   :preview="() => api.previewRemove(row.id)"
 *   @done="reload"
 * />
 * ```
 */
import { useI18n } from 'vue-i18n'
import { useDangerDelete, type ImpactItem } from '@/composables/useDangerDelete'

defineOptions({ name: 'DangerZone' })

const props = defineProps<{
  /** 被删对象的展示名（弹窗里回显） */
  title?: string
  /** 真删 */
  remove: () => Promise<unknown>
  /** 预演（`DELETE ?dry_run=1`），返回关联影响（数组或 `{impact}`） */
  preview?: () => Promise<ImpactItem[] | { impact?: ImpactItem[] }>
  /** 不允许删除（如已结项 / 已锁定） */
  disabled?: boolean
  disabledReason?: string
}>()

const emit = defineEmits<{ (e: 'done'): void }>()

const { t } = useI18n()
const { request } = useDangerDelete()

function onClick() {
  void request({
    title: props.title,
    remove: props.remove,
    preview: props.preview,
    onDone: () => emit('done'),
  })
}
</script>

<template>
  <div class="danger-zone">
    <span class="dz-text">{{ t('common.danger.zoneHint') }}</span>
    <el-tooltip v-if="props.disabled && props.disabledReason" :content="props.disabledReason">
      <span>
        <el-button type="danger" plain disabled>{{ t('common.danger.delete') }}</el-button>
      </span>
    </el-tooltip>
    <el-button v-else type="danger" plain @click="onClick">{{ t('common.danger.delete') }}</el-button>
  </div>

</template>

<style scoped>
.danger-zone {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-3);
  width: 100%;
}

.dz-text {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
