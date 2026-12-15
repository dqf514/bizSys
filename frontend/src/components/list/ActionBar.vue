<script setup lang="ts">
/**
 * 列表操作列统一组件：图标 + tooltip，超出 maxInline 个动作收进「更多」下拉。
 * 同一动作全站同一图标/颜色语义（ACTION_META）；perm 走 auth.hasPerm，confirm 走二次确认。
 */
import { computed, resolveComponent } from 'vue'
import { ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { useAuthStore } from '@/stores/auth'
import { useDangerDelete, type DangerDeleteRequest } from '@/composables/useDangerDelete'

export interface ActionItem {
  key: string
  /** tooltip 文案 i18n key */
  tip: string
  /** 覆盖默认图标（@element-plus/icons-vue 组件名） */
  icon?: string
  /** 危险动作（danger 色，默认 delete 系自动危险） */
  danger?: boolean
  disabled?: boolean
  /**
   * 行内异步动作进行中：为 true 时按钮转圈且不可再点。
   * **行内提交/审批类动作必须接上**，否则双击会产生两条重复的审批实例。
   */
  loading?: boolean
  /** 权限码，无权限则隐藏 */
  perm?: string
  /** 二次确认文案 i18n key；确认后才派发 select */
  confirm?: string
  /**
   * 危险动作的「删除预演」请求（0.53.0）。
   *
   * **删除类动作默认不渲染**（列表行里太容易误触）；只有两种情况会出现：
   * ① 页面显式传 `allow-danger`（没有详情页可放的兜底）；
   * ② 动作带了 `dangerRequest` —— 点击走全局「影响评估 + 确认」弹窗，而不是直接删。
   */
  dangerRequest?: () => DangerDeleteRequest
}

/** 删除类动作的 key（默认不在列表行里渲染） */
const DELETE_KEYS = new Set(['delete', 'remove'])

interface ActionMeta {
  icon: string
  danger?: boolean
}

/** 全站动作 → 图标/颜色语义映射 */
const ACTION_META: Record<string, ActionMeta> = {
  view: { icon: 'View' },
  detail: { icon: 'View' },
  preview: { icon: 'View' },
  edit: { icon: 'Edit' },
  delete: { icon: 'Delete', danger: true },
  remove: { icon: 'Delete', danger: true },
  submit: { icon: 'Promotion' },
  approve: { icon: 'CircleCheck' },
  reject: { icon: 'CircleClose', danger: true },
  withdraw: { icon: 'RefreshLeft' },
  transfer: { icon: 'Position' },
  addSign: { icon: 'CirclePlus' },
  assign: { icon: 'User' },
  export: { icon: 'Download' },
  download: { icon: 'Download' },
  upload: { icon: 'Upload' },
  seal: { icon: 'Stamp' },
  sealApply: { icon: 'Stamp' },
  confirm: { icon: 'CircleCheck' },
  review: { icon: 'CircleCheck' },
  invoice: { icon: 'Tickets' },
  enable: { icon: 'Open' },
  disable: { icon: 'TurnOff' },
  add: { icon: 'Plus' },
}

const props = withDefaults(
  defineProps<{
    actions: ActionItem[]
    maxInline?: number
    /** 允许渲染删除类动作（仅用于**没有详情页**可放的列表兜底） */
    allowDanger?: boolean
  }>(),
  { maxInline: 3, allowDanger: false },
)

const emit = defineEmits<{
  (e: 'select', key: string, action: ActionItem): void
}>()

const { t } = useI18n()
const auth = useAuthStore()

const danger = useDangerDelete()

const visible = computed(() =>
  props.actions.filter((a) => {
    if (a.perm && !auth.hasPerm(a.perm)) return false
    if (DELETE_KEYS.has(a.key) && !props.allowDanger && !a.dangerRequest) return false
    return true
  }),
)
const inline = computed(() =>
  visible.value.length <= props.maxInline ? visible.value : visible.value.slice(0, props.maxInline - 1),
)
const overflow = computed(() => visible.value.slice(inline.value.length))

function iconOf(a: ActionItem) {
  const name = a.icon || ACTION_META[a.key]?.icon || 'Document'
  return resolveComponent(name) as never
}

function isDanger(a: ActionItem) {
  return a.danger ?? ACTION_META[a.key]?.danger ?? false
}

async function onClick(a: ActionItem) {
  if (a.disabled || a.loading) return
  if (a.dangerRequest) {
    // 删除一律走「先评估关联影响、再确认」的全局弹窗
    void danger.request(a.dangerRequest())
    return
  }
  if (a.confirm) {
    try {
      await ElMessageBox.confirm(t(a.confirm), {
        type: 'warning',
        confirmButtonText: t('common.action.confirm'),
        cancelButtonText: t('common.action.cancel'),
      })
    } catch {
      return
    }
  }
  emit('select', a.key, a)
}
</script>

<template>
  <div class="action-bar">
    <el-tooltip v-for="a in inline" :key="a.key" :content="t(a.tip)" placement="top" :show-after="200">
      <el-button
        link
        :type="isDanger(a) ? 'danger' : 'primary'"
        :disabled="a.disabled"
        :loading="a.loading ?? false"
        class="action-btn"
        :aria-label="t(a.tip)"
        @click="onClick(a)"
      >
        <el-icon :size="15"><component :is="iconOf(a)" /></el-icon>
      </el-button>
    </el-tooltip>
    <el-dropdown
v-if="overflow.length" trigger="click" @command="(k: string) => {
      const a = overflow.find((x) => x.key === k)
      if (a) void onClick(a)
    }">
      <el-button link type="primary" class="action-btn" :aria-label="t('common.action.more')">
        <el-icon :size="15"><component :is="resolveComponent('MoreFilled') as never" /></el-icon>
      </el-button>
      <template #dropdown>
        <el-dropdown-menu>
          <el-dropdown-item
            v-for="a in overflow"
            :key="a.key"
            :command="a.key"
            :disabled="a.disabled || (a.loading ?? false)"
          >
            <span :class="{ 'is-danger': isDanger(a) }">{{ t(a.tip) }}</span>
          </el-dropdown-item>
        </el-dropdown-menu>
      </template>
    </el-dropdown>
  </div>
</template>

<style scoped>
.action-bar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: var(--bs-space-1);
  vertical-align: middle;
}

.action-btn {
  padding: 2px;
  height: auto;
}

.action-btn + .action-btn {
  margin-left: 0;
}

.is-danger {
  color: var(--bs-color-semantic-danger);
}
</style>
