<script setup lang="ts">
/** 全站统一页头：面包屑 + 标题 + 右侧操作区。样式复用 page.css 的 .bs-page-header 体系。 */
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { useAuthStore } from '@/stores/auth'
import type { MenuNode } from '@/api/types'

defineOptions({ name: 'PageHeader' })

const props = defineProps<{ title?: string }>()
const route = useRoute()
const auth = useAuthStore()
const { t, te } = useI18n()

function labelOf(node: MenuNode): string {
  if (node.titleKey && te(node.titleKey)) return t(node.titleKey)
  return node.name || node.path
}

const crumbs = computed<string[]>(() => {
  const menus = auth.menus || []
  const target = route.path
  let bestTrail: MenuNode[] = []
  let bestLen = -1

  function walk(nodes: MenuNode[], trail: MenuNode[]) {
    for (const node of nodes) {
      if (node.menuType === 'button' || node.visible === 0) continue
      const next = node.path ? [...trail, node] : trail
      if (node.path && (node.path === target || (node.path !== '/' && target.startsWith(`${node.path}/`)))) {
        if (node.path.length > bestLen) {
          bestLen = node.path.length
          bestTrail = next
        }
      }
      if (node.children?.length) walk(node.children, next)
    }
  }
  walk(menus, [])
  if (!bestTrail.length) return []
  const rawLabels = bestTrail.map(labelOf)
  const out: string[] = []
  for (const l of rawLabels) {
    if (l && out[out.length - 1] !== l) out.push(l)
  }
  // 末级与页标题重复时去掉末级，面包屑只承担「来自哪个分区/目录」的定位
  if (out.length && props.title && out[out.length - 1] === props.title) out.pop()
  return out
})
</script>

<template>
  <div class="bs-page-header">
    <div class="bs-page-heading">
      <nav v-if="crumbs.length" class="bs-breadcrumb" aria-label="Breadcrumb">
        <template v-for="(c, i) in crumbs" :key="`${i}-${c}`">
          <span v-if="i > 0" class="bs-breadcrumb-sep">/</span>
          <span class="bs-breadcrumb-item">{{ c }}</span>
        </template>
      </nav>
      <h1 class="bs-page-title">{{ title }}</h1>
    </div>
    <div v-if="$slots.actions" class="bs-page-actions">
      <slot name="actions" />
    </div>
  </div>
</template>

<style scoped>
.bs-page-heading {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.bs-breadcrumb {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.bs-breadcrumb-sep {
  color: var(--bs-color-border-strong);
}

@media (max-width: 767px) {
  .bs-breadcrumb {
    display: none;
  }
}
</style>
