<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { Delete, Star } from '@element-plus/icons-vue'
import { useIsMobile } from '@/composables/useIsMobile'
import { extractPresetValues, mergePresetModel, useFilterPresets, type FilterPreset } from '@/composables/useFilterPresets'

export interface SearchField {
  key: string
  labelKey: string
  type?: 'input' | 'select' | 'date' | 'daterange' | 'month'
  placeholderKey?: string
  options?: { label: string; value: string | number }[]
  width?: number
  span?: number
}

const props = defineProps<{
  fields: SearchField[]
  modelValue: Record<string, unknown>
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: Record<string, unknown>): void
  (e: 'search'): void
  (e: 'reset'): void
}>()

const { t } = useI18n()
const { isMobile } = useIsMobile()
const route = useRoute()
const mobileExpanded = ref(false)

const presetOpen = ref(false)
const presetName = ref('')
const { presets, save, remove } = useFilterPresets(computed(() => route.path))

const visibleFields = computed<SearchField[]>(() => {
  if (!isMobile.value || mobileExpanded.value || props.fields.length <= 1) return props.fields
  const qFields = props.fields.filter((f) => f.key === 'q')
  return qFields.length ? qFields : props.fields.slice(0, 1)
})
const hiddenFilterCount = computed(() => props.fields.length - visibleFields.value.length)
const showMobileToggle = computed(() => isMobile.value && props.fields.length > 1)

function fieldStyle(field: SearchField, fallbackWidth = 180) {
  return { width: isMobile.value ? '100%' : `${field.width ?? fallbackWidth}px` }
}

function getValue(key: string) {
  return props.modelValue[key]
}

function setValue(key: string, v: unknown) {
  emit('update:modelValue', { ...props.modelValue, [key]: v })
}

function placeholderOf(field: SearchField) {
  return field.placeholderKey
    ? t(field.placeholderKey)
    : t('common.form.placeholderInput')
}

function applyPreset(p: FilterPreset) {
  emit('update:modelValue', mergePresetModel(props.modelValue, props.fields, p.values))
  presetOpen.value = false
  emit('search')
}

function saveCurrentPreset() {
  const values = extractPresetValues(props.modelValue, props.fields)
  const result = save(presetName.value, values)
  if (result === 'ok') {
    presetName.value = ''
    ElMessage.success(t('common.search.presetSaved'))
  } else {
    ElMessage.warning(t('common.search.presetLimit'))
  }
}
</script>

<template>
  <div class="search-bar">
    <el-form inline label-position="top" class="search-form" @submit.prevent>
      <el-form-item
        v-for="field in visibleFields"
        :key="field.key"
        :label="t(field.labelKey)"
        class="search-item"
      >
        <el-select
          v-if="field.type === 'select'"
          :model-value="getValue(field.key) as string"
          :placeholder="t('common.form.placeholderSelect')"
          clearable
          :style="fieldStyle(field)"
          @update:model-value="setValue(field.key, $event)"
          @keyup.enter="emit('search')"
        >
          <el-option v-for="opt in field.options" :key="String(opt.value)" :label="opt.label" :value="opt.value" />
        </el-select>
        <el-date-picker
          v-else-if="field.type === 'daterange'"
          :model-value="getValue(field.key) as [string, string]"
          type="daterange"
          value-format="YYYY-MM-DD"
          :start-placeholder="t('common.form.startDate')"
          :end-placeholder="t('common.form.endDate')"
          :style="fieldStyle(field, 240)"
          @update:model-value="setValue(field.key, $event)"
        />
        <el-date-picker
          v-else-if="field.type === 'date'"
          :model-value="getValue(field.key) as string"
          type="date"
          value-format="YYYY-MM-DD"
          :placeholder="placeholderOf(field)"
          :style="fieldStyle(field)"
          @update:model-value="setValue(field.key, $event)"
        />
        <el-date-picker
          v-else-if="field.type === 'month'"
          :model-value="getValue(field.key) as string"
          type="month"
          value-format="YYYY-MM"
          :placeholder="placeholderOf(field)"
          :style="fieldStyle(field, 150)"
          @update:model-value="setValue(field.key, $event)"
        />
        <el-input
          v-else
          :model-value="getValue(field.key) as string"
          :placeholder="placeholderOf(field)"
          clearable
          :style="fieldStyle(field)"
          @update:model-value="setValue(field.key, $event)"
          @keyup.enter="emit('search')"
        />
      </el-form-item>

      <el-form-item class="search-btns">
        <el-button type="primary" @click="emit('search')">{{ t('common.action.search') }}</el-button>
        <el-button @click="emit('reset')">{{ t('common.action.reset') }}</el-button>
        <el-popover v-model:visible="presetOpen" placement="bottom-start" :width="300" trigger="click">
          <template #reference>
            <el-button class="preset-trigger" :aria-label="t('common.search.savedFilters')">
              <el-icon class="preset-icon"><Star /></el-icon>
              <span>{{ t('common.search.savedFilters') }}</span>
            </el-button>
          </template>
          <div class="preset-panel">
            <div v-if="presets.length" class="preset-list">
              <div v-for="p in presets" :key="p.name" class="preset-row">
                <button type="button" class="preset-apply" :title="p.name" @click="applyPreset(p)">
                  {{ p.name }}
                </button>
                <el-button
                  link
                  size="small"
                  class="preset-delete"
                  :aria-label="t('common.action.delete')"
                  :title="t('common.action.delete')"
                  @click="remove(p.name)"
                >
                  <el-icon><Delete /></el-icon>
                </el-button>
              </div>
            </div>
            <div v-else class="preset-empty">{{ t('common.search.emptyPresets') }}</div>
            <div class="preset-save-row">
              <el-input
                v-model="presetName"
                size="small"
                maxlength="40"
                :placeholder="t('common.search.presetNamePlaceholder')"
                @keyup.enter="saveCurrentPreset"
              />
              <el-button type="primary" size="small" :disabled="!presetName.trim()" @click="saveCurrentPreset">
                {{ t('common.action.save') }}
              </el-button>
            </div>
          </div>
        </el-popover>
        <el-button
          v-if="showMobileToggle"
          link
          type="primary"
          class="search-more-btn"
          @click="mobileExpanded = !mobileExpanded"
        >
          {{ mobileExpanded ? t('common.action.filterCollapse') : t('common.action.filterMore', { n: hiddenFilterCount }) }}
        </el-button>
      </el-form-item>
    </el-form>
    <slot />
  </div>
</template>

<style scoped>
@media (max-width: 767px) {
  .search-item {
    flex: 1 1 100%;
    width: 100%;
    margin-right: 0;
  }

  .search-item :deep(.el-select),
  .search-item :deep(.el-date-editor) {
    width: 100% !important;
  }

  .search-btns {
    flex: 1 1 100%;
  }
}

.search-form {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  align-items: flex-end;
}

.search-item {
  margin-right: 0;
  margin-bottom: 0;
}

.search-btns {
  margin-bottom: 0;
}

.preset-icon {
  margin-right: 4px;
}

.preset-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
  margin-bottom: var(--bs-space-2);
  max-height: 240px;
  overflow-y: auto;
}

.preset-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.preset-apply {
  flex: 1;
  min-width: 0;
  text-align: left;
  border: 0;
  background: transparent;
  color: var(--bs-color-fg-default, var(--bs-color-brand-primary));
  font-size: var(--bs-typography-font-size-sm);
  padding: 4px 6px;
  border-radius: 4px;
  cursor: pointer;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.preset-apply:hover {
  background: var(--bs-color-bg-inset);
}

.preset-delete {
  flex: none;
  margin-left: 0;
}

.preset-empty {
  padding: var(--bs-space-2) 0;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
  text-align: center;
}

.preset-save-row {
  display: flex;
  gap: var(--bs-space-2);
  margin-top: var(--bs-space-2);
}
</style>
