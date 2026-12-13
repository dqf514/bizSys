<script setup lang="ts">
/**
 * 项目下拉（模型中心 0.34.0）：报价 / 评审等单据选所属项目用。
 * 复用通用 `RemoteSelect`（远程搜索 + 回显），不另造选择器。
 */
import RemoteSelect, { type RemoteOption } from '@/components/form/RemoteSelect.vue'
import { listProjects } from '@/api/project'

const props = defineProps<{
  modelValue?: number | string | null
  placeholder?: string
  disabled?: boolean
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: number | string | null): void
  (e: 'change', v: number | string | null, option?: RemoteOption): void
}>()

async function fetch(q: string): Promise<RemoteOption[]> {
  try {
    const data = await listProjects({ q: q || undefined, size: 20 })
    return (data.items ?? []).map((p) => ({
      id: p.id,
      label: `${p.projectNo} · ${p.name}`,
      sub: p.customerName || '',
    }))
  } catch {
    return []
  }
}
</script>

<template>
  <RemoteSelect
    :model-value="props.modelValue ?? null"
    :fetch="fetch"
    :placeholder="props.placeholder"
    :disabled="props.disabled"
    @update:model-value="emit('update:modelValue', $event)"
    @change="(v, opt) => emit('change', v, opt)"
  />
</template>
