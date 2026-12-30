<script setup lang="ts">
/**
 * 工艺模板工序预览（模型中心 0.34.0）。
 *
 * 模板行里的 `phase` / `autoDocs` 一律是英文码（中文只做标签），这里按 i18n 键翻译，
 * 没登记的码原样回显 —— 模板是种子数据，出现新码时不该让页面崩。
 */
import { useI18n } from 'vue-i18n'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import type { ProcessTemplate, ProcessTemplateItem } from '@/api/types'

defineOptions({ name: 'TemplatePreview' })

const props = defineProps<{
  visible: boolean
  template: ProcessTemplate | null
  loading?: boolean
}>()

const emit = defineEmits<{ (e: 'update:visible', v: boolean): void }>()

const { t, te } = useI18n()

const columns: ListColumn[] = [
  { prop: 'code', labelKey: 'project.template.itemCode', width: 90 },
  { prop: 'name', labelKey: 'project.template.itemName', minWidth: 180 },
  { prop: 'days', labelKey: 'project.template.days', width: 80, align: 'right' },
  { prop: 'weight', labelKey: 'project.template.weight', width: 80, align: 'right' },
  { prop: 'dependsOn', labelKey: 'project.template.dependsOn', width: 120 },
  { prop: 'phase', labelKey: 'project.template.phase.title', width: 100 },
  { prop: 'flags', labelKey: 'project.template.flags', width: 150 },
  { prop: 'autoDocs', labelKey: 'project.template.autoDocs', width: 130 },
  { prop: 'personCatalog', labelKey: 'project.template.personCatalog', minWidth: 200, slot: 'personCatalog' },
  { prop: 'equipmentCatalog', labelKey: 'project.template.equipmentCatalog', minWidth: 200, slot: 'equipmentCatalog' },
]

function phaseLabel(phase: string): string {
  const key = `project.template.phase.${phase}`
  return te(key) ? t(key) : phase
}

function docLabel(doc: string): string {
  const key = `project.template.autoDoc.${doc}`
  return te(key) ? t(key) : doc
}

function catalogText(item: ProcessTemplateItem, cat: 'person' | 'equipment'): string {
  return (item.workCatalog ?? [])
    .filter((c) => c.category === cat)
    .map((c) => (c.hours !== undefined && c.hours !== null ? `${c.name} (${c.hours} h)` : c.name))
    .join(t('common.format.listSep'))
}
</script>

<template>
  <el-drawer
    :model-value="props.visible"
    :title="props.template ? `${props.template.code} · ${props.template.name}` : t('project.template.preview')"
    size="var(--bs-layout-drawer-xl)"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <div v-loading="props.loading" class="template-preview">
      <el-descriptions v-if="props.template" :column="3" border size="small">
        <el-descriptions-item :label="t('project.template.projectType')">
          {{ props.template.projectType }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.template.itemCount')">
          {{ props.template.itemCount }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.template.fixedDays')">
          {{ props.template.fixedDays }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('common.form.remark')" :span="3">
          {{ props.template.remark || '-' }}
        </el-descriptions-item>
      </el-descriptions>

      <ListTable
        :columns="columns"
        :data="props.template?.items ?? []"
        :loading="props.loading"
        row-key="code"
        :show-pagination="false"
      >
        <template #phase="{ row }">{{ phaseLabel(String(row.phase)) }}</template>
        <template #flags="{ row }">
          <el-tag v-if="row.isCritical" size="small" type="warning" effect="light" round>
            {{ t('project.template.critical') }}
          </el-tag>
          <el-tag v-if="row.gate" size="small" type="danger" effect="light" round>
            {{ t('project.template.gate') }}
          </el-tag>
          <span v-if="!row.isCritical && !row.gate">-</span>
        </template>
        <template #autoDocs="{ row }">
          <template v-if="(row.autoDocs ?? []).length">
            <el-tag
              v-for="doc in row.autoDocs"
              :key="doc"
              size="small"
              effect="plain"
              round
              class="doc-tag"
            >
              {{ docLabel(String(doc)) }}
            </el-tag>
          </template>
          <span v-else>-</span>
        </template>
        <template #personCatalog="{ row }">{{ catalogText(row as ProcessTemplateItem, 'person') || '-' }}</template>
        <template #equipmentCatalog="{ row }">{{ catalogText(row as ProcessTemplateItem, 'equipment') || '-' }}</template>
      </ListTable>
    </div>
  </el-drawer>
</template>

<style scoped>
.template-preview {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.doc-tag + .doc-tag {
  margin-left: var(--bs-space-1);
}
</style>
