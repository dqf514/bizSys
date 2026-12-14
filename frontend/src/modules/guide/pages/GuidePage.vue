<script setup lang="ts">
/**
 * 全站指南（0.50.0）：整个系统的说明书。
 *
 * - 内容源是 `src/modules/guide/guide.md`（随代码入库、随版本更新）；
 * - 左侧目录（h2/h3 自动生成）+ 顶部检索（按章节过滤）；
 * - 不占菜单：入口在侧栏左下角「反馈」下方。
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import guideMd from '../guide.md?raw'
import MdInline from '../components/MdInline.vue'
import { parseMarkdown, sectionText, toSections, toToc, type MdBlock } from '../markdown'

defineOptions({ name: 'GuidePage' })

const { t } = useI18n()

const blocks = parseMarkdown(guideMd)
const sections = toSections(blocks)
const toc = toToc(blocks)

const keyword = ref('')
const activeId = ref('')

const normalized = computed(() => keyword.value.trim().toLowerCase())

const visibleSections = computed(() => {
  if (!normalized.value) return sections
  return sections.filter((s) => sectionText(s).includes(normalized.value))
})

/** 检索时目录只列命中的章节 */
const visibleToc = computed(() => {
  if (!normalized.value) return toc
  const ids = new Set(visibleSections.value.map((s) => s.id))
  return toc.filter((item) => ids.has(item.id) || item.level === 3)
})

function jump(id: string) {
  activeId.value = id
  const el = document.getElementById(id)
  el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

function blockKey(block: MdBlock, index: number) {
  return `${block.type}-${block.id ?? index}`
}
</script>

<template>
  <div class="bs-page bs-page--scroll guide-page">
    <div class="guide-layout">
      <aside class="guide-side">
        <div class="guide-search">
          <el-input
            v-model="keyword"
            clearable
            :placeholder="t('common.guide.searchPlaceholder')"
            :aria-label="t('common.guide.search')"
          />
        </div>
        <div v-if="normalized" class="guide-count">
          {{ t('common.guide.resultCount', { count: visibleSections.length }) }}
        </div>
        <nav class="guide-toc" :aria-label="t('common.guide.toc')">
          <div class="guide-toc-title">{{ t('common.guide.toc') }}</div>
          <button
            v-for="item in visibleToc"
            :key="`${item.level}-${item.id}`"
            type="button"
            class="toc-item"
            :class="[`lv-${item.level}`, { active: activeId === item.id }]"
            @click="jump(item.id)"
          >
            {{ item.title }}
          </button>
        </nav>
      </aside>

      <main class="guide-main bs-page-card">
        <div v-if="!visibleSections.length" class="guide-empty">{{ t('common.guide.noResult') }}</div>

        <template v-for="(section, sIndex) in visibleSections" :key="section.id || `intro-${sIndex}`">
          <template v-for="(block, bIndex) in section.blocks" :key="blockKey(block, bIndex)">
            <h1 v-if="block.type === 'h1'" :id="block.id" class="gd-h1">
              <MdInline :text="block.text ?? ''" />
            </h1>
            <h2 v-else-if="block.type === 'h2'" :id="block.id" class="gd-h2">
              <MdInline :text="block.text ?? ''" />
            </h2>
            <h3 v-else-if="block.type === 'h3'" :id="block.id" class="gd-h3">
              <MdInline :text="block.text ?? ''" />
            </h3>
            <p v-else-if="block.type === 'p'" class="gd-p">
              <MdInline :text="block.text ?? ''" />
            </p>
            <ul v-else-if="block.type === 'ul'" class="gd-list">
              <li v-for="(item, i) in block.items" :key="i"><MdInline :text="item" /></li>
            </ul>
            <ol v-else-if="block.type === 'ol'" class="gd-list gd-ol">
              <li v-for="(item, i) in block.items" :key="i"><MdInline :text="item" /></li>
            </ol>
            <blockquote v-else-if="block.type === 'quote'" class="gd-quote">
              <MdInline :text="block.text ?? ''" />
            </blockquote>
            <pre v-else-if="block.type === 'code'" class="gd-code"><code>{{ block.code }}</code></pre>
            <div v-else-if="block.type === 'table'" class="gd-table-wrap">
              <table class="gd-table">
                <thead>
                  <tr>
                    <th v-for="(cell, i) in block.rows?.[0] ?? []" :key="i"><MdInline :text="cell" /></th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(row, r) in (block.rows ?? []).slice(1)" :key="r">
                    <td v-for="(cell, c) in row" :key="c"><MdInline :text="cell" /></td>
                  </tr>
                </tbody>
              </table>
            </div>
          </template>
        </template>
      </main>
    </div>
  </div>
</template>

<style scoped>
.guide-layout {
  display: grid;
  grid-template-columns: 260px 1fr;
  gap: var(--bs-space-4);
  align-items: start;
}

@media (max-width: 960px) {
  .guide-layout {
    grid-template-columns: 1fr;
  }
}

.guide-side {
  position: sticky;
  top: 0;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  max-height: calc(100vh - var(--bs-layout-topbar-height) - var(--bs-space-6));
}

.guide-count {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.guide-toc {
  flex: 1;
  min-height: 0;
  overflow-y: auto;
  padding: var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.guide-toc-title {
  padding: var(--bs-space-1) var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.06em;
  color: var(--bs-color-fg-muted);
}

.toc-item {
  display: block;
  width: 100%;
  padding: 4px var(--bs-space-2);
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
  text-align: left;
}

.toc-item.lv-3 {
  padding-left: var(--bs-space-4);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
}

.toc-item:hover {
  background: var(--bs-color-fill-hover);
  color: var(--bs-color-primary);
}

.toc-item.active {
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-primary);
}

.guide-main {
  min-width: 0;
  padding: var(--bs-space-5);
}

.guide-empty {
  padding: var(--bs-space-6) 0;
  text-align: center;
  color: var(--bs-color-fg-muted);
}

.gd-h1 {
  margin: 0 0 var(--bs-space-3);
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 700;
}

.gd-h2 {
  margin: var(--bs-space-5) 0 var(--bs-space-2);
  padding-bottom: var(--bs-space-1);
  border-bottom: 1px solid var(--bs-color-border-subtle);
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
}

.gd-h3 {
  margin: var(--bs-space-4) 0 var(--bs-space-2);
  font-size: var(--bs-typography-font-size-md);
  font-weight: 600;
}

.gd-p {
  margin: 0 0 var(--bs-space-2);
  line-height: 1.7;
}

.gd-list {
  margin: 0 0 var(--bs-space-3);
  padding-left: var(--bs-space-5);
  line-height: 1.7;
}

.gd-quote {
  margin: 0 0 var(--bs-space-3);
  padding: var(--bs-space-2) var(--bs-space-3);
  border-left: 3px solid var(--bs-color-primary);
  background: var(--bs-color-fill-light);
  color: var(--bs-color-fg-secondary);
}

.gd-code {
  margin: 0 0 var(--bs-space-3);
  padding: var(--bs-space-3);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-light);
  overflow-x: auto;
  font-size: var(--bs-typography-font-size-sm);
}

.gd-table-wrap {
  margin: 0 0 var(--bs-space-3);
  overflow-x: auto;
}

.gd-table {
  width: 100%;
  border-collapse: collapse;
  font-size: var(--bs-typography-font-size-sm);
}

.gd-table th,
.gd-table td {
  padding: 6px var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  text-align: left;
  vertical-align: top;
}

.gd-table th {
  background: var(--bs-color-fill-light);
  font-weight: 600;
}

.guide-main :deep(a) {
  color: var(--bs-color-primary);
}
</style>
