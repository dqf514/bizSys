<script setup lang="ts">
/**
 * 统一选人下拉（0.89.0）：全站「选人」一律走这里，不再各自拉 `/admin/users/options` 全量。
 *
 * 设计口径：
 * - **搜索优先**：未设范围时打开下拉不罗列全员，输入姓名 / 账号 / 部门后才检索
 *   （旧实现按 id 取前 20 个，会把与场景无关的人列出来，如「叉车司机」里出现董事长）；
 * - **范围可选**：`role`（角色 code）/ `deptId`（部门 id）进一步收窄候选；设了范围时
 *   打开即列出范围内候选（如叉车司机只在本岗位角色里选）；
 * - **已选回显**：通过 `ids=` 按 id 解析已选人员（含已停用账号），编辑态不显示成数字 id；
 * - **同名消歧**：选项右侧显示「账号 · 部门」。
 */
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { userOptions, type UserOption } from '@/api/admin'

export interface UserSelectOption {
  id: number
  label: string
  sub?: string
  deptName?: string
}

const props = withDefaults(
  defineProps<{
    modelValue?: number | number[] | null
    multiple?: boolean
    /** 限定角色 code（如叉车司机岗位角色）；空 = 不限 */
    role?: string
    /** 限定部门 id（用户主部门）；null = 不限 */
    deptId?: number | null
    placeholder?: string
    disabled?: boolean
    clearable?: boolean
    width?: string | number
  }>(),
  {
    modelValue: null,
    multiple: false,
    role: '',
    deptId: null,
    placeholder: '',
    disabled: false,
    clearable: true,
    width: '100%',
  },
)

const emit = defineEmits<{
  (e: 'update:modelValue', v: number | number[] | null): void
  (e: 'change', v: number | number[] | null, option?: UserSelectOption | UserSelectOption[]): void
}>()

const { t } = useI18n()
const loading = ref(false)
const keyword = ref('')
const searched = ref<UserOption[]>([])
const cache = ref<Record<number, UserOption>>({})
let timer: ReturnType<typeof setTimeout> | null = null
let seq = 0

const scoped = computed(() => !!(props.role || '').trim() || props.deptId != null)

const selectedIds = computed<number[]>(() => {
  const v = props.modelValue
  if (Array.isArray(v)) {
    return v.map((x) => Number(x)).filter((n) => Number.isFinite(n))
  }
  if (v === null || v === undefined || v === ('' as unknown)) return []
  const n = Number(v)
  return Number.isFinite(n) ? [n] : []
})

function remember(list: UserOption[]) {
  if (!list.length) return
  const next = { ...cache.value }
  for (const item of list) next[item.id] = item
  cache.value = next
}

const options = computed<UserOption[]>(() => {
  const out: UserOption[] = []
  const seen = new Set<number>()
  for (const id of selectedIds.value) {
    const hit = cache.value[id]
    if (hit && !seen.has(hit.id)) {
      out.push(hit)
      seen.add(hit.id)
    }
  }
  for (const item of searched.value) {
    if (!seen.has(item.id)) {
      out.push(item)
      seen.add(item.id)
    }
  }
  return out
})

/** 无范围且未输入关键词时：不给候选（避免下拉一打开就是「前 20 个账号」） */
const hintVisible = computed(
  () => !loading.value && !keyword.value.trim() && !scoped.value && searched.value.length === 0,
)

async function resolveSelected() {
  const missing = selectedIds.value.filter((id) => !cache.value[id])
  if (!missing.length) return
  try {
    const rows = await userOptions(undefined, { ids: missing })
    remember(rows ?? [])
  } catch {
    /* 回显失败不阻塞表单：用户仍可搜索重选 */
  }
}

async function search(q: string) {
  keyword.value = q
  const kw = q.trim()
  if (!kw && !scoped.value) {
    searched.value = []
    loading.value = false
    return
  }
  const current = ++seq
  loading.value = true
  try {
    const rows = await userOptions(kw || undefined, {
      role: (props.role || '').trim() || undefined,
      deptId: props.deptId ?? undefined,
    })
    if (current !== seq) return
    const list = rows ?? []
    remember(list)
    searched.value = list
  } catch {
    if (current === seq) searched.value = []
  } finally {
    if (current === seq) loading.value = false
  }
}

function debounceSearch(q: string) {
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => void search(q), 250)
}

function onChange(val: number | number[] | null | undefined) {
  let next: number | number[] | null
  if (props.multiple) {
    next = Array.isArray(val) ? val.map((x) => Number(x)) : []
  } else {
    next = val === null || val === undefined || val === ('' as unknown) ? null : Number(val)
  }
  emit('update:modelValue', next)
  if (props.multiple) {
    const ids = (next as number[]) ?? []
    emit('change', next, ids.map((id) => cache.value[id]).filter(Boolean) as UserSelectOption[])
  } else {
    const id = next as number | null
    emit('change', next, id != null ? (cache.value[id] as UserSelectOption | undefined) : undefined)
  }
}

watch(
  () => [props.modelValue, props.role, props.deptId],
  () => {
    void resolveSelected()
  },
  { immediate: true, deep: true },
)

onBeforeUnmount(() => {
  if (timer) clearTimeout(timer)
})
</script>

<template>
  <el-select
    :model-value="multiple ? selectedIds : (selectedIds[0] ?? null)"
    :multiple="multiple"
    :placeholder="placeholder || t('common.form.userSearchHint')"
    :loading="loading"
    :disabled="disabled"
    :clearable="clearable"
    filterable
    remote
    :remote-method="debounceSearch"
    :style="{ width: typeof width === 'number' ? width + 'px' : width }"
    class="user-select"
    @change="onChange"
    @visible-change="(v: boolean) => { if (v) { keyword = ''; void search('') } }"
  >
    <el-option
      v-if="hintVisible"
      disabled
      :label="t('common.form.userSearchHint')"
      value="__user_select_hint__"
    />
    <el-option v-for="opt in options" :key="opt.id" :label="opt.label" :value="opt.id">
      <div class="user-select-option">
        <span>{{ opt.label }}</span>
        <span v-if="opt.sub || opt.deptName" class="user-select-sub">
          {{ [opt.sub, opt.deptName].filter(Boolean).join(' · ') }}
        </span>
      </div>
    </el-option>
  </el-select>
</template>

<style scoped>
.user-select-option {
  display: flex;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.user-select-sub {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
