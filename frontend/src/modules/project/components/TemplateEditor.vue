<script setup lang="ts">
/**
 * 工艺模板编辑抽屉（0.111.0，FB202612300002）：
 * 支持新建/编辑/复制预填、所有工序字段自定义、行上移/下移/增删，
 * 工种（person）与设备（equipment）分两列展示，每列支持多个条目并各自填写工时（小时）。
 */
import { onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { Bottom, Close, Plus, Top } from '@element-plus/icons-vue'
import { createTemplate, getTemplate, listRateCards, updateTemplate } from '@/api/project'
import { useDictOptions } from '@/composables/useDict'

defineOptions({ name: 'TemplateEditor' })

const props = withDefaults(
  defineProps<{
    visible: boolean
    templateCode?: string | null
    preset?: Record<string, unknown> | null
  }>(),
  { templateCode: null, preset: null },
)

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved'): void
}>()

const { t, te } = useI18n()

const projectTypeOpts = useDictOptions('mc_project_type')
const phaseOpts = useDictOptions('mc_phase')
const bizBlockOpts = useDictOptions('biz_block')
const centerOpts = useDictOptions('biz_center')
const taskTypeOpts = useDictOptions('task_type')

const personOptions = ref<{ label: string; value: string }[]>([])
const equipmentOptions = ref<{ label: string; value: string }[]>([])

interface CatalogDraft {
  name: string
  category: string
  hours?: number
}

interface ItemDraft {
  id?: number
  code: string
  name: string
  days: number
  weight: number
  dependsOn: string
  isCritical: boolean
  gate: boolean
  phase: string
  taskType: string
  bizBlock: string
  center: string
  autoDocs: string[]
  personCatalog: CatalogDraft[]
  equipmentCatalog: CatalogDraft[]
}

const saving = ref(false)
const loading = ref(false)
const form = reactive({
  code: '',
  name: '',
  projectType: '',
  fixedDays: undefined as number | undefined,
  remark: '',
  status: 'enabled',
  items: [] as ItemDraft[],
})

function emptyItem(seq: number): ItemDraft {
  return {
    code: String(seq * 100).padStart(4, '0'),
    name: '',
    days: 0,
    weight: 1,
    dependsOn: '',
    isCritical: false,
    gate: false,
    phase: '',
    taskType: '',
    bizBlock: '',
    center: '',
    autoDocs: [],
    personCatalog: [],
    equipmentCatalog: [],
  }
}

function fillFromRaw(raw: Record<string, unknown>) {
  form.code = String(raw.code || '')
  form.name = String(raw.name || '')
  form.projectType = String(raw.projectType || '')
  form.fixedDays = raw.fixedDays === undefined || raw.fixedDays === null ? undefined : Number(raw.fixedDays)
  form.remark = String(raw.remark || '')
  form.status = String(raw.status || 'enabled')
  const items = (raw.items || []) as Record<string, unknown>[]
  form.items = items.map((it) => {
    const catalog = (it.workCatalog || []) as CatalogDraft[]
    return {
      id: props.templateCode ? (it.id as number | undefined) : undefined,
      code: String(it.code || ''),
      name: String(it.name || ''),
      days: Number(it.days || 0),
      weight: Number(it.weight ?? 1),
      dependsOn: String(it.dependsOn || ''),
      isCritical: Boolean(it.isCritical),
      gate: Boolean(it.gate),
      phase: String(it.phase || ''),
      taskType: String(it.taskType || ''),
      bizBlock: String(it.bizBlock || ''),
      center: String(it.center || ''),
      autoDocs: Array.isArray(it.autoDocs) ? (it.autoDocs as string[]) : [],
      personCatalog: catalog
        .filter((c) => c.category === 'person')
        .map((c) => ({ name: c.name, category: 'person', hours: c.hours })),
      equipmentCatalog: catalog
        .filter((c) => c.category === 'equipment')
        .map((c) => ({ name: c.name, category: 'equipment', hours: c.hours })),
    }
  })
}

watch(
  () => [props.visible, props.templateCode] as const,
  async ([visible, code]) => {
    if (!visible) return
    loading.value = true
    try {
      if (code) {
        const detail = await getTemplate(code)
        fillFromRaw(detail as unknown as Record<string, unknown>)
      } else if (props.preset) {
        fillFromRaw(props.preset)
        form.code = `${form.code}_copy`.slice(0, 32)
      } else {
        form.code = ''
        form.name = ''
        form.projectType = ''
        form.fixedDays = undefined
        form.remark = ''
        form.status = 'enabled'
        form.items = [emptyItem(1)]
      }
    } catch {
      /* http notified */
    } finally {
      loading.value = false
    }
  },
  { immediate: true },
)

onMounted(async () => {
  try {
    const cards = (await listRateCards()).items || []
    personOptions.value = cards
      .filter((c) => c.category === 'person')
      .map((c) => ({ label: c.name, value: c.name }))
    equipmentOptions.value = cards
      .filter((c) => c.category === 'equipment')
      .map((c) => ({ label: c.name, value: c.name }))
  } catch {
    /* rate card options optional */
  }
})

function moveItem(index: number, delta: number) {
  const target = index + delta
  if (target < 0 || target >= form.items.length) return
  const arr = form.items
  const [moved] = arr.splice(index, 1)
  if (moved) arr.splice(target, 0, moved)
}

function addItem() {
  form.items.push(emptyItem(form.items.length + 1))
}

function removeItem(index: number) {
  form.items.splice(index, 1)
}

function autoDocLabel(code: string): string {
  const key = `project.template.autoDoc.${code}`
  return te(key) ? t(key) : code
}

function autoDocOptionsFor(item: ItemDraft) {
  return item.autoDocs.map((d) => ({ label: autoDocLabel(d), value: d }))
}

async function save() {
  const code = form.code.trim()
  if (!/^[A-Za-z0-9_-]{1,32}$/.test(code)) {
    ElMessage.warning(t('project.template.codeInvalid'))
    return
  }
  if (!form.name.trim()) {
    ElMessage.warning(t('project.template.nameRequired'))
    return
  }
  for (const [i, it] of form.items.entries()) {
    if (!it.name.trim()) {
      ElMessage.warning(t('project.template.itemNameRequired', { n: i + 1 }))
      return
    }
  }
  saving.value = true
  try {
    const payload = {
      code,
      name: form.name.trim(),
      projectType: form.projectType,
      fixedDays: form.fixedDays === undefined ? null : form.fixedDays,
      remark: form.remark,
      status: form.status,
      items: form.items.map((it) => ({
        id: it.id,
        code: it.code,
        name: it.name.trim(),
        days: it.days,
        weight: it.weight,
        dependsOn: it.dependsOn,
        isCritical: it.isCritical,
        gate: it.gate,
        phase: it.phase,
        taskType: it.taskType,
        bizBlock: it.bizBlock,
        center: it.center,
        autoDocs: it.autoDocs,
        workCatalog: [
          ...it.personCatalog
            .filter((c) => c.name.trim())
            .map((c) => ({ name: c.name.trim(), category: 'person', hours: c.hours ?? 0 })),
          ...it.equipmentCatalog
            .filter((c) => c.name.trim())
            .map((c) => ({ name: c.name.trim(), category: 'equipment', hours: c.hours ?? 0 })),
        ],
      })),
    }
    if (props.templateCode) await updateTemplate(props.templateCode, payload)
    else await createTemplate(payload)
    ElMessage.success(t('common.message.saveSuccess'))
    emit('saved')
    emit('update:visible', false)
  } catch {
    /* http notified */
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <el-drawer
    :model-value="props.visible"
    :title="props.templateCode ? t('project.template.editTitle') : t('project.template.createTitle')"
    size="var(--bs-layout-drawer-xl)"
    append-to-body
    destroy-on-close
    @update:model-value="emit('update:visible', $event)"
  >
    <div v-loading="loading" class="tpl-editor">
      <el-form :model="form" label-position="top" class="meta-form">
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item :label="t('project.template.code')" required>
              <el-input v-model="form.code" maxlength="32" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="t('project.template.name')" required>
              <el-input v-model="form.name" maxlength="64" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="t('project.template.projectType')">
              <el-select v-model="form.projectType" filterable allow-create clearable style="width: 100%">
                <el-option v-for="o in projectTypeOpts.opts.value" :key="o.value" :label="o.label" :value="o.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="t('project.template.fixedDays')">
              <el-input-number
                v-model="form.fixedDays"
                :min="0"
                :precision="0"
                controls-position="right"
                :placeholder="t('project.template.autoDaysTip')"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="t('common.form.status')">
              <el-select v-model="form.status" style="width: 100%">
                <el-option :label="t('project.template.enabledLabel')" value="enabled" />
                <el-option :label="t('project.template.disabledLabel')" value="disabled" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="t('common.form.remark')">
              <el-input v-model="form.remark" maxlength="500" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>

      <div class="items-header">
        <span class="items-title">{{ t('project.template.itemsTitle') }}</span>
        <el-button type="primary" plain size="small" :icon="Plus" @click="addItem">
          {{ t('project.template.addItem') }}
        </el-button>
      </div>

      <el-table :data="form.items" border size="small" row-key="code">
        <el-table-column :label="t('project.template.moveCol')" width="128" fixed="left">
          <template #default="{ $index }">
            <div class="move-cell">
              <span>{{ $index + 1 }}</span>
              <el-button
                link
                size="small"
                :disabled="$index === 0"
                :aria-label="t('project.template.moveUp')"
                @click="moveItem($index, -1)"
              >
                <el-icon><Top /></el-icon>
              </el-button>
              <el-button
                link
                size="small"
                :disabled="$index === form.items.length - 1"
                :aria-label="t('project.template.moveDown')"
                @click="moveItem($index, 1)"
              >
                <el-icon><Bottom /></el-icon>
              </el-button>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.itemCode')" width="110">
          <template #default="{ row: item }"><el-input v-model="item.code" maxlength="32" size="small" /></template>
        </el-table-column>
        <el-table-column :label="t('project.template.itemName')" width="180">
          <template #default="{ row: item }"><el-input v-model="item.name" maxlength="128" size="small" /></template>
        </el-table-column>
        <el-table-column :label="t('project.template.days')" width="100">
          <template #default="{ row: item }">
            <el-input-number v-model="item.days" :min="0" :precision="0" controls-position="right" size="small" style="width: 100%" />
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.weight')" width="100">
          <template #default="{ row: item }">
            <el-input-number v-model="item.weight" :min="0" :precision="2" controls-position="right" size="small" style="width: 100%" />
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.dependsOn')" width="120">
          <template #default="{ row: item }"><el-input v-model="item.dependsOn" size="small" /></template>
        </el-table-column>
        <el-table-column :label="t('project.template.phase.title')" width="130">
          <template #default="{ row: item }">
            <el-select v-model="item.phase" filterable allow-create clearable size="small" style="width: 100%">
              <el-option v-for="o in phaseOpts.opts.value" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.flags')" width="130">
          <template #default="{ row: item }">
            <el-checkbox v-model="item.isCritical" size="small">{{ t('project.template.critical') }}</el-checkbox>
            <el-checkbox v-model="item.gate" size="small">{{ t('project.template.gate') }}</el-checkbox>
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.personCatalog')" min-width="280">
          <template #default="{ row: item }">
            <div v-for="(c, ci) in item.personCatalog" :key="ci" class="cat-line">
              <el-select v-model="c.name" filterable allow-create size="small" class="cat-name">
                <el-option v-for="o in personOptions" :key="o.value" :label="o.label" :value="o.value" />
              </el-select>
              <el-input-number
                v-model="c.hours"
                :min="0"
                :precision="2"
                controls-position="right"
                size="small"
                :placeholder="t('project.template.hoursShort')"
                class="cat-hours"
              />
              <el-button link type="danger" size="small" @click="item.personCatalog.splice(ci, 1)">
                <el-icon><Close /></el-icon>
              </el-button>
            </div>
            <el-button
              link
              type="primary"
              size="small"
              @click="item.personCatalog.push({ name: '', category: 'person', hours: 0 })"
            >
              + {{ t('project.template.addPersonItem') }}
            </el-button>
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.equipmentCatalog')" min-width="280">
          <template #default="{ row: item }">
            <div v-for="(c, ci) in item.equipmentCatalog" :key="ci" class="cat-line">
              <el-select v-model="c.name" filterable allow-create size="small" class="cat-name">
                <el-option v-for="o in equipmentOptions" :key="o.value" :label="o.label" :value="o.value" />
              </el-select>
              <el-input-number
                v-model="c.hours"
                :min="0"
                :precision="2"
                controls-position="right"
                size="small"
                :placeholder="t('project.template.hoursShort')"
                class="cat-hours"
              />
              <el-button link type="danger" size="small" @click="item.equipmentCatalog.splice(ci, 1)">
                <el-icon><Close /></el-icon>
              </el-button>
            </div>
            <el-button
              link
              type="primary"
              size="small"
              @click="item.equipmentCatalog.push({ name: '', category: 'equipment', hours: 0 })"
            >
              + {{ t('project.template.addEquipmentItem') }}
            </el-button>
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.taskType')" width="130">
          <template #default="{ row: item }">
            <el-select v-model="item.taskType" filterable allow-create clearable size="small" style="width: 100%">
              <el-option v-for="o in taskTypeOpts.opts.value" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.bizBlock')" width="140">
          <template #default="{ row: item }">
            <el-select v-model="item.bizBlock" filterable allow-create clearable size="small" style="width: 100%">
              <el-option v-for="o in bizBlockOpts.opts.value" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.center')" width="130">
          <template #default="{ row: item }">
            <el-select v-model="item.center" filterable allow-create clearable size="small" style="width: 100%">
              <el-option v-for="o in centerOpts.opts.value" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column :label="t('project.template.autoDocs')" width="170">
          <template #default="{ row: item }">
            <el-select v-model="item.autoDocs" multiple filterable allow-create size="small" style="width: 100%">
              <el-option v-for="o in autoDocOptionsFor(item)" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.action.operate')" width="80" fixed="right">
          <template #default="{ $index }">
            <el-button link type="danger" size="small" @click="removeItem($index)">
              {{ t('common.action.delete') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <template #footer>
      <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-drawer>
</template>

<style scoped>
.meta-form {
  margin-bottom: var(--bs-space-3);
}

.items-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--bs-space-2);
}

.items-title {
  font-weight: 600;
}

.move-cell {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
}

.cat-line {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  margin-bottom: var(--bs-space-1);
}

.cat-name {
  flex: 1 1 auto;
  min-width: 0;
}

.cat-hours {
  flex: 0 0 34%;
  width: 34%;
}
</style>
