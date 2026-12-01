<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import type { OaField, OaResourceItem, OaResourceValue } from '@/api/types'
import { searchOaResources } from '@/api/oa'

const props = withDefaults(defineProps<{ field: OaField; modelValue?: unknown; disabled?: boolean }>(), {
  disabled: false,
})
const emit = defineEmits<{
  'update:modelValue': [OaResourceValue | OaResourceValue[] | null]
  pick: [OaResourceItem | null]
}>()
const { t } = useI18n()
const loading = ref(false)
const items = ref<OaResourceItem[]>([])
const keyword = ref('')
const multiple = computed(() => props.field.props?.multiple === true)
const selected = computed({
  get: () => (multiple.value ? ((props.modelValue as OaResourceValue[]) ?? []).map((item) => item.id) : ((props.modelValue as OaResourceValue)?.id ?? null)),
  set: (value: number | number[] | null) => {
    if (multiple.value) {
      const ids = Array.isArray(value) ? value : []
      emit('update:modelValue', ids.map((id) => {
        const item = items.value.find((row) => row.id === id)
        return { id, name: item?.label ?? String(id) }
      }))
      return
    }
    const item = items.value.find((row) => row.id === value)
    emit('update:modelValue', item ? { id: item.id, name: item.label } : null)
    emit('pick', item ?? null)
  },
})

async function load() {
  loading.value = true
  try {
    const result = await searchOaResources('oa_instance', {
      q: keyword.value,
      page: 1,
      size: 50,
      formKeys: props.field.relatedFormKeys ?? [],
    })
    items.value = result.items
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <el-select
    v-model="selected"
    :multiple="multiple"
    :loading="loading"
    filterable
    remote
    clearable
    collapse-tags
    collapse-tags-tooltip
    :disabled="disabled"
    :placeholder="field.placeholder || t('oa.form.resourcePlaceholder')"
    :remote-method="(value: string) => { keyword = value; void load() }"
    class="related-form-field"
    @visible-change="(visible: boolean) => { if (visible) void load() }"
  >
    <el-option v-for="item in items" :key="item.id" :value="item.id" :label="`${item.label} · ${item.sub}`" />
  </el-select>
</template>

<style scoped>
.related-form-field {
  width: 100%;
}
</style>
