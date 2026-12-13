<script setup lang="ts">
/**
 * 工艺模板（模型中心 0.34.0）。
 *
 * 模板是**种子数据**（3 个内置模板），列表全量返回、本地关键词过滤；
 * 工序明细按需点「预览」拉 `GET /project/templates/{code}`。
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import TemplatePreview from '../components/TemplatePreview.vue'
import { getTemplate, listTemplates } from '@/api/project'
import type { ProcessTemplate } from '@/api/types'

defineOptions({ name: 'TemplateList' })

const { t } = useI18n()

const loading = ref(false)
const rows = ref<ProcessTemplate[]>([])
const searchModel = ref<Record<string, unknown>>({ q: '' })

const searchFields: SearchField[] = [
  { key: 'q', labelKey: 'project.template.name', placeholderKey: 'project.template.searchPlaceholder', width: 220 },
]

const filtered = computed(() => {
  const q = String(searchModel.value.q || '').trim().toLowerCase()
  if (!q) return rows.value
  return rows.value.filter(
    (r) => r.code.toLowerCase().includes(q) || r.name.toLowerCase().includes(q),
  )
})

const columns: ListColumn[] = [
  { prop: 'code', labelKey: 'project.template.code', width: 150 },
  { prop: 'name', labelKey: 'project.template.name', minWidth: 200 },
  { prop: 'projectType', labelKey: 'project.template.projectType', width: 150 },
  { prop: 'itemCount', labelKey: 'project.template.itemCount', width: 100, align: 'right' },
  { prop: 'fixedDays', labelKey: 'project.template.fixedDays', width: 110, align: 'right' },
  { prop: 'status', labelKey: 'common.form.status', width: 100 },
  { prop: 'remark', labelKey: 'common.form.remark', minWidth: 180 },
]

async function load() {
  loading.value = true
  try {
    rows.value = (await listTemplates()).items ?? []
  } catch {
    rows.value = []
  } finally {
    loading.value = false
  }
}

onMounted(() => void load())

const preview = ref<{ visible: boolean; loading: boolean; template: ProcessTemplate | null }>({
  visible: false,
  loading: false,
  template: null,
})

async function openPreview(row: ProcessTemplate) {
  preview.value.visible = true
  preview.value.loading = true
  try {
    preview.value.template = await getTemplate(row.code)
  } catch {
    preview.value.template = null
  } finally {
    preview.value.loading = false
  }
}

function actions(): ActionItem[] {
  return [{ key: 'preview', tip: 'project.template.preview' }]
}

function onAction(key: string, row: ProcessTemplate) {
  if (key === 'preview') void openPreview(row)
}

function resetSearch() {
  searchModel.value = { q: '' }
}
</script>

<template>
  <ListPage :title="t('project.template.title')" :loading="loading">
    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="() => undefined" @reset="resetSearch" />
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="filtered"
        :loading="loading"
        row-key="code"
        :show-pagination="false"
      >
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="90"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar :actions="actions()" @select="(k) => onAction(k, row)" />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <TemplatePreview
    v-model:visible="preview.visible"
    :template="preview.template"
    :loading="preview.loading"
  />
</template>
