<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { SHORTCUT_PALETTE, useShortcuts, type Shortcut } from '@/composables/useShortcuts'
import { useTabsStore } from '@/stores/tabs'

const route = useRoute()
const router = useRouter()
const { t, te } = useI18n()
const { shortcuts, canAdd, addCurrent, remove, setColor, reorder } = useShortcuts()
const tabsStore = useTabsStore()
const openTabs = computed(() => tabsStore.tabs)

function tabLabel(tab: { title: string; titleKey?: string; path: string }) {
  if (tab.titleKey && te(tab.titleKey)) return t(tab.titleKey)
  return tab.title || tab.path
}

function goOpenTab(fullPath: string) {
  if (fullPath && route.fullPath !== fullPath) void router.push(fullPath)
}

function closeOpenTab(tab: { key: string; fullPath: string; path: string }) {
  const idx = tabsStore.tabs.findIndex((t) => t.key === tab.key)
  const closingCurrent = route.path === tab.path || route.fullPath === tab.fullPath
  const neighbor = tabsStore.tabs[idx + 1] ?? tabsStore.tabs[idx - 1]
  tabsStore.close(tab.key, false)
  if (closingCurrent && !tabsStore.tabs.some((t) => t.key === tab.key)) {
    void router.push(neighbor ? neighbor.fullPath || neighbor.path : '/workbench')
  }
}

const PALETTE = SHORTCUT_PALETTE

function go(shortcut: Shortcut) {
  if (route.path !== shortcut.path) router.push(shortcut.path)
}

// ---- drag to reorder (same hand-rolled pattern as SideNav sort dialog) ----
const dragIndex = ref(-1)

function onDragStart(i: number) {
  dragIndex.value = i
}

function onDrop(i: number) {
  const from = dragIndex.value
  dragIndex.value = -1
  reorder(from, i)
}

// ---- color palette popover ----
const paletteFor = ref<string | null>(null)
const palettePos = ref({ x: 0, y: 0 })

function openPalette(e: MouseEvent, path: string) {
  e.preventDefault()
  paletteFor.value = path
  palettePos.value = { x: e.clientX, y: e.clientY + 6 }
}

function pickColor(color: string) {
  const path = paletteFor.value
  paletteFor.value = null
  if (path) setColor(path, color)
}

function hidePalette() {
  paletteFor.value = null
}

function onDocKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') hidePalette()
}

onMounted(() => {
  document.addEventListener('click', hidePalette)
  document.addEventListener('keydown', onDocKeydown)
})

onUnmounted(() => {
  document.removeEventListener('click', hidePalette)
  document.removeEventListener('keydown', onDocKeydown)
})
</script>

<template>
  <div class="shortcut-bar">
    <div class="chip-list">
      <div
        v-for="(s, i) in shortcuts"
        :key="s.path"
        class="chip"
        :class="[`c-${s.color}`, { active: s.path === route.path, dragging: dragIndex === i }]"
        draggable="true"
        role="button"
        tabindex="0"
        :title="s.path"
        @click="go(s)"
        @keydown.enter.prevent="go(s)"
        @keydown.space.prevent="go(s)"
        @contextmenu="openPalette($event, s.path)"
        @dragstart="onDragStart(i)"
        @dragover.prevent
        @drop="onDrop(i)"
        @dragend="dragIndex = -1"
      >
        <span class="chip-title">{{ s.title }}</span>
        <button
          class="chip-close"
          type="button"
          :title="t('common.shortcut.remove')"
          :aria-label="t('common.shortcut.remove')"
          @click.stop="remove(s.path)"
        >
          ×
        </button>
      </div>
      <span v-if="!shortcuts.length" class="empty-hint">{{ t('common.shortcut.emptyHint') }}</span>
    </div>
    <button
      v-if="canAdd"
      class="add-btn"
      type="button"
      :title="t('common.shortcut.add')"
      :aria-label="t('common.shortcut.add')"
      @click="addCurrent"
    >
      +
    </button>

    <el-popover v-if="openTabs.length" trigger="click" placement="bottom-end" width="250">
      <template #reference>
        <button type="button" class="open-tabs-btn" :title="t('common.shortcut.openTabs')">
          {{ openTabs.length }}
        </button>
      </template>
      <div class="open-tabs-list">
        <div
          v-for="tab in openTabs"
          :key="tab.key"
          class="open-tab-row"
          :class="{ active: route.path === tab.path }"
        >
          <button type="button" class="open-tab-link" @click="goOpenTab(tab.fullPath || tab.path)">
            {{ tabLabel(tab) }}
          </button>
          <button
            type="button"
            class="open-tab-close"
            :title="t('common.shortcut.remove')"
            :aria-label="t('common.shortcut.remove')"
            @click.stop="closeOpenTab(tab)"
          >
            ×
          </button>
        </div>
      </div>
    </el-popover>

    <teleport to="body">
      <Transition name="pop">
        <div
          v-if="paletteFor"
          class="palette-pop"
          role="menu"
          :aria-label="t('common.shortcut.color')"
          :style="{ left: palettePos.x + 'px', top: palettePos.y + 'px' }"
          @click.stop
        >
          <button
            v-for="c in PALETTE"
            :key="c"
            class="swatch"
            :class="`c-${c}`"
            type="button"
            role="menuitem"
            :title="t('common.shortcut.color')"
            :aria-label="t('common.shortcut.color')"
            @click="pickColor(c)"
          />
        </div>
      </Transition>
    </teleport>
  </div>
</template>

<style scoped>
.open-tabs-btn {
  min-width: 28px;
  height: 24px;
  padding: 0 8px;
  border: 1px solid var(--bs-color-border-default);
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-bg-surface);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
  cursor: pointer;
}

.open-tabs-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  max-height: 360px;
  overflow-y: auto;
}

.open-tab-row {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  padding: 2px 4px;
  border-radius: var(--bs-radius-sm);
}

.open-tab-row.active {
  background: var(--bs-color-brand-primary-soft);
}

.open-tab-link {
  flex: 1;
  min-width: 0;
  border: none;
  background: transparent;
  color: var(--bs-color-fg-default);
  text-align: left;
  font-size: var(--bs-typography-font-size-sm);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  cursor: pointer;
}

.open-tab-close {
  width: 24px;
  height: 24px;
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  cursor: pointer;
}

.shortcut-bar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  height: var(--bs-layout-tabbar-height);
  flex-shrink: 0;
  padding: 0 var(--bs-space-2);
  border-bottom: 1px solid var(--bs-color-border-default);
  background: var(--bs-color-bg-surface);
}

.chip-list {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  flex: 1;
  min-width: 0;
  height: 100%;
  overflow-x: auto;
  overflow-y: hidden;
}

.chip {
  --chip-c: var(--bs-color-fg-muted);
  display: inline-flex;
  align-items: center;
  gap: 4px;
  height: 24px;
  max-width: 180px;
  padding: 0 10px;
  border-radius: var(--bs-radius-full);
  background: color-mix(in srgb, var(--chip-c) 14%, transparent);
  color: color-mix(in srgb, var(--chip-c) 65%, var(--bs-color-fg-default));
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
  user-select: none;
  white-space: nowrap;
}

.chip:hover {
  background: color-mix(in srgb, var(--chip-c) 22%, transparent);
}

.chip.active {
  box-shadow: inset 0 0 0 1.5px color-mix(in srgb, var(--chip-c) 75%, transparent);
  font-weight: 600;
}

.chip.dragging {
  opacity: 0.5;
}

.chip-title {
  overflow: hidden;
  text-overflow: ellipsis;
}

.chip-close {
  flex: none;
  width: 24px;
  height: 24px;
  border: none;
  border-radius: var(--bs-radius-full);
  background: transparent;
  color: inherit;
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1;
  cursor: pointer;
  opacity: 0;
}

.chip:hover .chip-close,
.chip:focus-within .chip-close {
  opacity: 1;
}

.chip-close:hover {
  background: color-mix(in srgb, var(--chip-c) 30%, transparent);
}

.empty-hint {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  white-space: nowrap;
}

.add-btn {
  flex: none;
  width: 24px;
  height: 24px;
  border: 1px dashed var(--bs-color-border-strong);
  border-radius: var(--bs-radius-full);
  background: transparent;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-md);
  line-height: 1;
  cursor: pointer;
}

.add-btn:hover {
  border-color: var(--bs-color-primary);
  color: var(--bs-color-primary);
}

.palette-pop {
  position: fixed;
  z-index: 3000;
  display: flex;
  gap: 6px;
  padding: 6px 8px;
  border: 1px solid var(--bs-color-border-default);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-elevated);
  box-shadow: var(--bs-shadow-elevation3);
}

.swatch {
  --chip-c: var(--bs-color-fg-muted);
  width: 18px;
  height: 18px;
  padding: 0;
  border: 2px solid transparent;
  border-radius: var(--bs-radius-full);
  background: color-mix(in srgb, var(--chip-c) 55%, var(--bs-color-bg-elevated));
  cursor: pointer;
}

.swatch:hover {
  border-color: color-mix(in srgb, var(--chip-c) 80%, transparent);
}

/* preset palette: 取 --bs-color-chart-1..8 语义色板（背景/文字经 color-mix 派生，明暗主题均可读） */
.c-a {
  --chip-c: var(--bs-color-chart-1);
}

.c-b {
  --chip-c: var(--bs-color-chart-2);
}

.c-c {
  --chip-c: var(--bs-color-chart-3);
}

.c-d {
  --chip-c: var(--bs-color-chart-4);
}

.c-e {
  --chip-c: var(--bs-color-chart-5);
}

.c-f {
  --chip-c: var(--bs-color-chart-6);
}

.c-g {
  --chip-c: var(--bs-color-chart-7);
}

.c-h {
  --chip-c: var(--bs-color-chart-8);
}
</style>
