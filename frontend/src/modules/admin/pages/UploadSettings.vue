<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import PageHeader from '@/components/common/PageHeader.vue'
import {
  clearUploadModulePolicy,
  getUploadSettings,
  updateUploadModulePolicy,
  updateUploadSettings,
  type UploadModulePolicy,
} from '@/api/uploadSettings'

defineOptions({ name: 'UploadSettings' })

const { t } = useI18n()

const loading = ref(false)
const savingGlobal = ref(false)
const globalForm = reactive({ allowedExt: [] as string[], maxMb: 0 })
const envExt = ref<string[]>([])
const envMb = ref(0)
const modules = ref<UploadModulePolicy[]>([])

/** 扩展名候选 = 环境变量默认 ∪ 所有模块域内上限 */
const extSuggestions = computed(() => {
  const set = new Set<string>(envExt.value)
  for (const m of modules.value) for (const e of m.ceiling ?? []) set.add(e)
  return Array.from(set).sort()
})

async function load() {
  loading.value = true
  try {
    const data = await getUploadSettings()
    globalForm.allowedExt = data.global.configuredExt ?? []
    globalForm.maxMb = data.global.configuredMb ?? 0
    envExt.value = data.global.envExt ?? []
    envMb.value = data.global.envMb ?? 0
    modules.value = data.modules ?? []
  } catch {
    /* http 层已提示 */
  } finally {
    loading.value = false
  }
}

onMounted(() => void load())

async function saveGlobal() {
  savingGlobal.value = true
  try {
    const data = await updateUploadSettings({
      allowedExt: globalForm.allowedExt,
      maxMb: globalForm.maxMb,
    })
    globalForm.allowedExt = data.global.configuredExt ?? []
    globalForm.maxMb = data.global.configuredMb ?? 0
    modules.value = data.modules ?? []
    ElMessage.success(t('admin.uploadSettings.global.saved'))
  } catch {
    /* http 层已提示 */
  } finally {
    savingGlobal.value = false
  }
}

// ---------------- 分项设置对话框 ----------------
const dlg = reactive({
  visible: false,
  module: '',
  label: '',
  ceiling: null as string[] | null,
  sizeCapMb: null as number | null,
  allowedExt: [] as string[],
  maxMb: 0,
  saving: false,
})

function openDialog(row: UploadModulePolicy) {
  dlg.visible = true
  dlg.module = row.module
  dlg.label = t(row.labelKey)
  dlg.ceiling = row.ceiling
  dlg.sizeCapMb = row.sizeCapMb
  dlg.allowedExt = [...(row.overrideExt ?? [])]
  dlg.maxMb = row.overrideMb ?? 0
}

const dlgExtOptions = computed(() => (dlg.ceiling ? dlg.ceiling : extSuggestions.value))
const dlgMaxMbLimit = computed(() => dlg.sizeCapMb ?? 4096)

async function saveDialog() {
  dlg.saving = true
  try {
    const res = await updateUploadModulePolicy(dlg.module, {
      allowedExt: dlg.allowedExt,
      maxMb: dlg.maxMb,
    })
    const idx = modules.value.findIndex((m) => m.module === dlg.module)
    if (idx >= 0) {
      modules.value[idx] = { ...modules.value[idx], ...res, overrideExt: dlg.allowedExt, overrideMb: dlg.maxMb || null, overridden: true }
    }
    dlg.visible = false
    ElMessage.success(t('admin.uploadSettings.dialog.saved'))
  } catch {
    /* http 层已提示 */
  } finally {
    dlg.saving = false
  }
}

async function clearOverride(row: UploadModulePolicy) {
  try {
    await ElMessageBox.confirm(t('admin.uploadSettings.table.clear'), t('admin.uploadSettings.table.colActions'), {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await clearUploadModulePolicy(row.module)
    // 整表重拉：被清除的模块恢复继承，生效值由后端重算
    const fresh = await getUploadSettings()
    modules.value = fresh.modules
    ElMessage.success(t('admin.uploadSettings.table.cleared'))
  } catch {
    /* http 层已提示 */
  }
}

function sourceText(source: string) {
  return t(`admin.uploadSettings.source.${source}`)
}
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <PageHeader :title="t('admin.uploadSettings.title')">
      <template #actions>
        <el-button
          v-permission="'admin:upload:edit'"
          type="primary"
          :loading="savingGlobal"
          @click="saveGlobal()"
        >
          {{ t('common.action.save') }}
        </el-button>
      </template>
    </PageHeader>

    <div class="settings-subtitle">{{ t('admin.uploadSettings.subtitle') }}</div>

    <!-- 总设置 -->
    <el-card shadow="never" class="section-card">
      <template #header>
        <span class="card-title">{{ t('admin.uploadSettings.global.title') }}</span>
      </template>
      <el-form label-position="top" v-loading="loading">
        <el-form-item :label="t('admin.uploadSettings.global.allowedExt')">
          <el-select
            v-model="globalForm.allowedExt"
            multiple
            filterable
            allow-create
            default-first-option
            :placeholder="t('admin.uploadSettings.global.allowedExtTip')"
            style="width: 100%"
          >
            <el-option v-for="ext in extSuggestions" :key="ext" :label="ext" :value="ext" />
          </el-select>
          <div class="settings-tip">{{ t('admin.uploadSettings.global.allowedExtTip') }}</div>
        </el-form-item>
        <el-form-item :label="t('admin.uploadSettings.global.maxMb')">
          <el-input-number v-model="globalForm.maxMb" :min="0" :max="4096" />
          <div class="settings-tip">
            {{ t('admin.uploadSettings.global.maxMbTip', { n: envMb }) }} ·
            {{ t('admin.uploadSettings.global.envExt') }}: {{ envExt.join(', ') }}
          </div>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 分项设置 -->
    <el-card shadow="never" class="section-card">
      <template #header>
        <span class="card-title">{{ t('admin.uploadSettings.table.title') }}</span>
        <span class="settings-tip header-tip">{{ t('admin.uploadSettings.table.subtitle') }}</span>
      </template>
      <el-table :data="modules" size="small" v-loading="loading">
        <el-table-column :label="t('admin.uploadSettings.table.colModule')" min-width="180">
          <template #default="{ row }">
            <span>{{ t(row.labelKey) }}</span>
            <el-tag v-if="row.noteKey" size="small" type="info" class="row-tag">
              {{ t(row.noteKey) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.uploadSettings.table.colCeiling')" min-width="220">
          <template #default="{ row }">
            <template v-if="row.ceiling">
              <el-tag v-for="ext in row.ceiling" :key="ext" size="small" class="row-tag">{{ ext }}</el-tag>
              <el-tag v-if="row.sizeCapMb" size="small" type="warning" class="row-tag">
                {{ t('admin.uploadSettings.table.sizeCap', { n: row.sizeCapMb }) }}
              </el-tag>
            </template>
            <span v-else class="muted">{{ t('admin.uploadSettings.table.noCeiling') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.uploadSettings.table.colEffectiveExt')" min-width="220">
          <template #default="{ row }">
            <span class="ext-list">{{ row.allowedExt.join(', ') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.uploadSettings.table.colMaxMb')" width="110" align="center">
          <template #default="{ row }">{{ row.maxMb }} MB</template>
        </el-table-column>
        <el-table-column :label="t('admin.uploadSettings.table.colSource')" width="120" align="center">
          <template #default="{ row }">
            <el-tag size="small" :type="row.source === 'module' ? 'success' : 'info'">
              {{ sourceText(row.source) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.uploadSettings.table.colStatus')" width="100" align="center">
          <template #default="{ row }">
            <el-tag size="small" :type="row.overridden ? 'warning' : 'info'">
              {{ row.overridden ? t('admin.uploadSettings.table.overridden') : t('admin.uploadSettings.table.inherit') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('admin.uploadSettings.table.colActions')" width="170" align="center" fixed="right">
          <template #default="{ row }">
            <el-button
              v-permission="'admin:upload:edit'"
              link
              type="primary"
              @click="openDialog(row)"
            >
              {{ t('admin.uploadSettings.table.edit') }}
            </el-button>
            <el-button
              v-if="row.overridden"
              v-permission="'admin:upload:edit'"
              link
              type="danger"
              @click="clearOverride(row)"
            >
              {{ t('admin.uploadSettings.table.clear') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- 分项设置对话框 -->
    <el-dialog v-model="dlg.visible" :title="t('admin.uploadSettings.dialog.title', { module: dlg.label })" width="560px">
      <el-form label-position="top">
        <el-form-item v-if="dlg.ceiling" :label="t('admin.uploadSettings.dialog.ceiling')">
          <el-tag v-for="ext in dlg.ceiling" :key="ext" size="small" class="row-tag">{{ ext }}</el-tag>
        </el-form-item>
        <el-form-item :label="t('admin.uploadSettings.dialog.allowedExt')">
          <el-select
            v-model="dlg.allowedExt"
            multiple
            filterable
            allow-create
            default-first-option
            :placeholder="t('admin.uploadSettings.dialog.allowedExtTip')"
            style="width: 100%"
          >
            <el-option v-for="ext in dlgExtOptions" :key="ext" :label="ext" :value="ext" />
          </el-select>
          <div class="settings-tip">{{ t('admin.uploadSettings.dialog.allowedExtTip') }}</div>
        </el-form-item>
        <el-form-item :label="t('admin.uploadSettings.dialog.maxMb')">
          <el-input-number v-model="dlg.maxMb" :min="0" :max="dlgMaxMbLimit" />
          <div class="settings-tip">{{ t('admin.uploadSettings.dialog.maxMbTip') }}</div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="dlg.saving" @click="saveDialog()">
          {{ t('common.action.save') }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.settings-subtitle {
  margin-bottom: var(--bs-space-3);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.section-card {
  margin-bottom: var(--bs-space-3);
}

.card-title {
  font-weight: 600;
}

.header-tip {
  margin-left: var(--bs-space-2);
}

.settings-tip {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.row-tag {
  margin-right: var(--bs-space-1);
}

.ext-list {
  word-break: break-all;
}

.muted {
  color: var(--bs-color-fg-muted);
}
</style>