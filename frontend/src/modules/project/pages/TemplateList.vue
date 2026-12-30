<script setup lang="ts">
/**
 * 工艺模板（模型中心 0.34.0 起；0.111.0 支持完整增删改/复制与工序行编辑）。
 *
 * 列表全量返回、本地关键词过滤；查看走 `TemplatePreview` 抽屉，编辑/复制/新建走 `TemplateEditor`。
 */
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import TemplatePreview from '../components/TemplatePreview.vue'
import TemplateEditor from '../components/TemplateEditor.vue'
import { deleteTemplate, getTemplate, listTemplates } from '@/api/project'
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
  { prop: 'code', labelKey: 'project.template.code', width: 150, slot: 'code' },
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

const editor = ref<{ visible: boolean; templateCode: string | null; preset: Record<string, unknown> | null }>({
  visible: false,
  templateCode: null,
  preset: null,
})

function openCreate() {
  editor.value = { visible: true, templateCode: null, preset: null }
}

function openEdit(row: ProcessTemplate) {
  editor.value = { visible: true, templateCode: row.code, preset: null }
}

async function openCopy(row: ProcessTemplate) {
  try {
    const detail = await getTemplate(row.code)
    editor.value = { visible: true, templateCode: null, preset: detail as unknown as Record<string, unknown> }
  } catch {
    /* http notified */
  }
}

function actions(row: ProcessTemplate): ActionItem[] {
  return [
    { key: 'preview', tip: 'project.template.preview', icon: 'View' },
    { key: 'edit', tip: 'common.action.edit', icon: 'EditPen', perm: 'project:template:edit' },
    { key: 'copy', tip: 'project.template.copy', icon: 'CopyDocument', perm: 'project:template:create' },
    {
      key: 'delete',
      tip: 'common.action.delete',
      icon: 'Delete',
      perm: 'project:template:delete',
      dangerRequest: () => ({
        title: row.name || row.code,
        remove: () => deleteTemplate(row.code),
        onDone: async () => {
          await load()
        },
      }),
    },
  ]
}

function onAction(key: string, row: ProcessTemplate) {
  if (key === 'preview') void openPreview(row)
  else if (key === 'edit') openEdit(row)
  else if (key === 'copy') void openCopy(row)
}

function resetSearch() {
  searchModel.value = { q: '' }
}
</script>

<template>
  <ListPage :title="t('project.template.title')" :loading="loading">
    <template #actions>
      <el-button v-permission="'project:template:create'" type="primary" size="small" @click="openCreate">
        {{ t('project.template.create') }}
      </el-button>
    </template>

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
        <template #code="{ row }">
          <el-button link type="primary" @click="openPreview(row as ProcessTemplate)">{{ row.code }}</el-button>
        </template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="200"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar :actions="actions(row as ProcessTemplate)" @select="(k: string) => onAction(k, row as ProcessTemplate)" />
            </template>
          </el-table-column>
        </template>
        <template #cardFooter="{ row }">
          <ActionBar :actions="actions(row as ProcessTemplate)" @select="(k: string) => onAction(k, row as ProcessTemplate)" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <TemplatePreview
    v-model:visible="preview.visible"
    :template="preview.template"
    :loading="preview.loading"
  />
  <TemplateEditor
    v-model:visible="editor.visible"
    :template-code="editor.templateCode"
    :preset="editor.preset"
    @saved="load"
  />
</template>
