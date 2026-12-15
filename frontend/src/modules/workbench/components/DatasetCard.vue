<script setup lang="ts">
/**
 * 通用列表数据集卡片（0.52.0）。
 *
 * `datasets.ts` 里 `kind: 'list'` 的数据集都用它渲染：标题 + 「查看全部」+ 若干行，
 * **每行带深链**（点整行直接跳到对应内容）。
 */
import { onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import WidgetShell from './WidgetShell.vue'
import type { DatasetDef, DatasetRow } from '../datasets'

defineOptions({ name: 'DatasetCard' })

const props = defineProps<{ def: DatasetDef }>()

const { t } = useI18n()
const router = useRouter()

const rows = ref<DatasetRow[]>([])
const loading = ref(false)

async function load() {
  if (!props.def.load) return
  loading.value = true
  try {
    rows.value = await props.def.load()
  } catch {
    rows.value = []
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
})

watch(
  () => props.def.key,
  () => {
    void load()
  },
)
</script>

<template>
  <WidgetShell :title="t(def.labelKey)" :loading="loading">
    <template #actions>
      <el-button v-if="def.link" link type="primary" @click="router.push(def.link)">
        {{ t('workbench.viewAll') }}
      </el-button>
    </template>

    <div v-if="rows.length" class="ds-list">
      <button
        v-for="(row, index) in rows"
        :key="index"
        type="button"
        class="ds-row"
        :class="[row.tone ?? '', { clickable: !!row.to }]"
        @click="row.to && router.push(row.to)"
      >
        <span class="ds-title">{{ row.title }}</span>
        <span v-if="row.meta" class="ds-meta">{{ row.meta }}</span>
      </button>
    </div>
    <el-empty v-else :description="t(def.emptyKey ?? 'workbench.dataset.empty')" :image-size="56" />
  </WidgetShell>
</template>

<style scoped>
.ds-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.ds-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-3);
  width: 100%;
  padding: var(--bs-space-2);
  border: none;
  border-left: 3px solid transparent;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  text-align: left;
}

.ds-row.clickable {
  cursor: pointer;
}

.ds-row.clickable:hover {
  background: var(--bs-color-fill-hover);
  color: var(--bs-color-primary);
}

.ds-row.danger {
  border-left-color: var(--bs-color-semantic-danger);
}

.ds-row.warning {
  border-left-color: var(--bs-color-semantic-warning);
}

.ds-title {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ds-meta {
  flex: none;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
