<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'

export interface RemoteOption {
  id: number | string
  label: string
  sub?: string
  /** option payloads may carry extra keys (e.g. customer payOrg) passed through on change */
  [key: string]: unknown
}

const props = withDefaults(
  defineProps<{
    modelValue?: number | string | null
    fetch: (q: string) => Promise<RemoteOption[]>
    placeholder?: string
    disabled?: boolean
    clearable?: boolean
    allowCreate?: boolean
    width?: string | number
    /** 必须输入关键词才检索（打开下拉不先拉一页候选 —— 人员等大表用它避免罗列全员） */
    requireQuery?: boolean
  }>(),
  {
    modelValue: null,
    clearable: true,
    disabled: false,
    allowCreate: false,
    width: '100%',
    requireQuery: false,
  },
)

const emit = defineEmits<{
  (e: 'update:modelValue', v: number | string | null): void
  (e: 'change', v: number | string | null, option?: RemoteOption): void
}>()

const { t } = useI18n()
const loading = ref(false)
const options = ref<RemoteOption[]>([])
const selectedLabel = ref('')
const keyword = ref('')
let timer: ReturnType<typeof setTimeout> | null = null
let seq = 0

const hintVisible = computed(
  () => props.requireQuery && !keyword.value.trim() && !loading.value && options.value.length === 0,
)

async function search(q: string) {
  keyword.value = q
  if (props.requireQuery && !q.trim()) {
    options.value = []
    return
  }
  const current = ++seq
  loading.value = true
  try {
    const list = await props.fetch(q)
    if (current === seq) options.value = list
  } catch {
    if (current === seq) options.value = []
  } finally {
    if (current === seq) loading.value = false
  }
}

function debounceSearch(q: string) {
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => void search(q), 300)
}

function onChange(val: number | string | null) {
  emit('update:modelValue', val)
  const opt = options.value.find((o) => String(o.id) === String(val))
  emit('change', val, opt)
  selectedLabel.value = opt?.label ?? ''
}

watch(
  () => props.modelValue,
  (v) => {
    if (v === null || v === undefined || v === '') {
      selectedLabel.value = ''
      return
    }
    const opt = options.value.find((o) => String(o.id) === String(v))
    if (opt) selectedLabel.value = opt.label
    else {
      // load initial value once（requireQuery 时按已选值本身检索，避免落在「前 20 个」之外）
      void search(props.requireQuery ? String(v) : '').then(() => {
        const found = options.value.find((o) => String(o.id) === String(v))
        if (found) selectedLabel.value = found.label
      })
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer)
})
</script>

<template>
  <el-select
    :model-value="props.modelValue ?? undefined"
    :placeholder="props.placeholder || t('common.form.placeholderSelect')"
    :loading="loading"
    :disabled="props.disabled"
    :clearable="props.clearable"
    filterable
    remote
    :remote-method="debounceSearch"
    :style="{ width: typeof props.width === 'number' ? props.width + 'px' : props.width }"
    @change="onChange"
    @visible-change="(v: boolean) => { if (v && !props.requireQuery) void search('') }"
  >
    <el-option
      v-if="hintVisible"
      disabled
      :label="t('common.form.userSearchHint')"
      value="__remote_select_hint__"
    />
    <el-option v-for="opt in options" :key="String(opt.id)" :label="opt.label" :value="opt.id">
      <div class="remote-option">
        <span>{{ opt.label }}</span>
        <span v-if="opt.sub" class="remote-sub">{{ opt.sub }}</span>
      </div>
    </el-option>
  </el-select>
</template>

<style scoped>
.remote-option {
  display: flex;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.remote-sub {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
