<script setup lang="ts">
import { customerOptions } from '@/api/crm'
import RemoteSelect from './RemoteSelect.vue'
import type { CustomerOption } from '@/api/types'

const props = withDefaults(
  defineProps<{
    modelValue?: number | string | null
    placeholder?: string
    disabled?: boolean
    width?: string | number
    /** 候选过滤：customer=仅客户（含 both）；supplier=仅供应商（含 both）；''=不过滤。
     *  默认 customer —— 本组件的所有使用方（合同/报价/项目/人员备案/账号/营收）都是客户语境，
     *  不过滤会让 partner_type=supplier 的往来单位混进客户下拉（线上反馈 FB202612160007）。 */
    partnerType?: string
  }>(),
  { partnerType: 'customer' },
)

const emit = defineEmits<{
  (e: 'update:modelValue', v: number | string | null): void
  (e: 'change', v: number | string | null, option?: CustomerOption): void
}>()

async function fetch(q: string) {
  try {
    const list = await customerOptions(q, 20, props.partnerType)
    // keep the full payload (payOrg/taxNo/contactPerson/contactPhone) for auto-fill on change
    return (list ?? []).map((x) => ({ ...x }))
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
    :width="props.width ?? '100%'"
    @update:model-value="emit('update:modelValue', $event)"
    @change="(v, opt) => emit('change', v, opt as CustomerOption | undefined)"
  />
</template>
