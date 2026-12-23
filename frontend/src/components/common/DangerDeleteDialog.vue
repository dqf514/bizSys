<script setup lang="ts">
/**
 * 危险删除确认弹窗（0.53.0）。
 *
 * - 明确告知「先进回收站、保留期内可恢复、超期自动清除」；
 * - 列出**关联影响**（谁还在引用它），有影响时必须勾选确认才能删。
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import type { ImpactItem } from '@/composables/useDangerDelete'

defineOptions({ name: 'DangerDeleteDialog' })

const props = defineProps<{
  visible: boolean
  title?: string
  items: ImpactItem[]
  loading?: boolean
  deleting?: boolean
  previewError?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'confirm'): void
}>()

const { t } = useI18n()
const acknowledged = ref(false)

watch(
  () => props.visible,
  (open) => {
    if (open) acknowledged.value = false
  },
)

const hasImpact = computed(() => props.items.length > 0)
const totalRefs = computed(() => props.items.reduce((sum, i) => sum + (i.count || 0), 0))
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    :title="t('common.danger.title')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <div v-loading="props.loading" class="dd-body">
      <el-alert :title="t('common.danger.recycleHint')" type="warning" :closable="false" show-icon />
      <el-alert v-if="props.previewError" :title="t('common.danger.previewFailed')" type="error" :closable="false" show-icon />

      <div class="dd-target">
        {{ t('common.danger.target') }}: <b>{{ props.title || '-' }}</b>
      </div>

      <template v-if="hasImpact">
        <div class="dd-impact-title">
          {{ t('common.danger.impactTitle', { count: totalRefs }) }}
        </div>
        <ul class="dd-impact">
          <li v-for="item in props.items" :key="`${item.table}.${item.column}`">
            <span>{{ item.label }}</span>
            <span class="dd-count">{{ item.count }}</span>
          </li>
        </ul>
      </template>
      <div v-else class="dd-no-impact">{{ t('common.danger.noImpact') }}</div>

      <el-checkbox v-model="acknowledged" class="dd-ack" :disabled="props.previewError || props.loading">{{ t('common.danger.acknowledge') }}</el-checkbox>
    </div>

    <template #footer>
      <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button
        type="danger"
        :disabled="!acknowledged || props.previewError || props.loading"
        :loading="props.deleting"
        @click="emit('confirm')"
      >
        {{ t('common.danger.confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.dd-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.dd-target {
  font-size: var(--bs-typography-font-size-sm);
  word-break: break-all;
}

.dd-impact-title {
  font-weight: 600;
  color: var(--bs-color-semantic-danger);
}

.dd-impact {
  margin: 0;
  padding-left: var(--bs-space-5);
  font-size: var(--bs-typography-font-size-sm);
}

.dd-impact li {
  display: flex;
  justify-content: space-between;
  gap: var(--bs-space-3);
}

.dd-count {
  font-weight: 600;
}

.dd-no-impact {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}

.dd-ack {
  margin-top: var(--bs-space-1);
}
</style>
