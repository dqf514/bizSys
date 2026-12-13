<script setup lang="ts">
/**
 * 费率卡（模型中心 0.34.0）。
 *
 * **目录是派生的**：可选项来自工艺模板工序行的 `work_catalog` 并集（人员在前、设备在后），
 * 这里只填「一小时多少钱」；未配置的行不落库（`configured=false`），保存时按
 * 「类别 + 名称」upsert。
 */
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import { listRateCards, saveRateCards } from '@/api/project'
import type { RateCardItem } from '@/api/types'

defineOptions({ name: 'RateCardList' })

const { t } = useI18n()

const loading = ref(false)
const saving = ref(false)
/** 目录项没有唯一 id（未配置时 id=0），补一个 `类别:名称` 作为行键 */
type Row = RateCardItem & { uid: string }
const rows = ref<Row[]>([])
const searchModel = ref<Record<string, unknown>>({ q: '', category: '' })

const categoryOptions = computed(() => [
  { label: t('project.rateCard.category.person'), value: 'person' },
  { label: t('project.rateCard.category.equipment'), value: 'equipment' },
])

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'project.rateCard.name', placeholderKey: 'project.rateCard.searchPlaceholder', width: 220 },
  { key: 'category', labelKey: 'project.rateCard.category.title', type: 'select', options: categoryOptions.value, width: 160 },
])

const filtered = computed(() => {
  const q = String(searchModel.value.q || '').trim().toLowerCase()
  const category = String(searchModel.value.category || '')
  return rows.value.filter((r) => {
    if (category && r.category !== category) return false
    if (q && !r.name.toLowerCase().includes(q)) return false
    return true
  })
})

const columns: ListColumn[] = [
  { prop: 'category', labelKey: 'project.rateCard.category.title', width: 110 },
  { prop: 'name', labelKey: 'project.rateCard.name', minWidth: 180 },
  { prop: 'hourRate', labelKey: 'project.rateCard.hourRate', width: 180 },
  { prop: 'note', labelKey: 'common.form.remark', minWidth: 200 },
  { prop: 'configured', labelKey: 'project.rateCard.configured', width: 110 },
]

async function load() {
  loading.value = true
  try {
    rows.value = ((await listRateCards()).items ?? []).map((r) => ({ ...r, uid: `${r.category}:${r.name}` }))
  } catch {
    rows.value = []
  } finally {
    loading.value = false
  }
}

onMounted(() => void load())

function resetSearch() {
  searchModel.value = { q: '', category: '' }
}

/** 未配置且费率 / 备注都为空的行不提交 —— 否则会把整个目录写成 0 费率 */
function payload() {
  return rows.value
    .filter((r) => r.configured || Number(r.hourRate) > 0 || (r.note || '').trim() !== '')
    .map((r) => ({ category: r.category, name: r.name, hourRate: Number(r.hourRate) || 0, note: r.note || '' }))
}

async function save() {
  saving.value = true
  try {
    const res = await saveRateCards(payload())
    rows.value = (res.items ?? []).map((r) => ({ ...r, uid: `${r.category}:${r.name}` }))
    ElMessage.success(t('common.message.saveSuccess'))
  } catch {
    /* http notifies */
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ListPage :title="t('project.rateCard.title')" :loading="loading">
    <template #actions>
      <el-button v-permission="'project:rateCard:edit'" type="primary" size="small" :loading="saving" @click="save">
        {{ t('project.rateCard.save') }}
      </el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="() => undefined" @reset="resetSearch" />
    </template>

    <template #table>
      <el-alert :title="t('project.rateCard.saveHint')" type="info" :closable="false" class="rate-hint" />
      <ListTable
        :columns="columns"
        :data="filtered"
        :loading="loading"
        row-key="uid"
        :show-pagination="false"
      >
        <template #category="{ row }">
          <el-tag size="small" effect="light" round :type="row.category === 'person' ? 'primary' : 'info'">
            {{ row.category === 'person' ? t('project.rateCard.category.person') : t('project.rateCard.category.equipment') }}
          </el-tag>
        </template>
        <template #hourRate="{ row }">
          <el-input-number
            v-model="row.hourRate"
            :min="0"
            :max="100000"
            :precision="2"
            size="small"
            style="width: 100%"
          />
        </template>
        <template #note="{ row }">
          <el-input v-model="row.note" size="small" maxlength="200" />
        </template>
        <template #configured="{ row }">
          <el-tag size="small" effect="light" round :type="row.configured ? 'success' : 'info'">
            {{ row.configured ? t('project.rateCard.configured') : t('project.rateCard.notConfigured') }}
          </el-tag>
        </template>
      </ListTable>
    </template>
  </ListPage>
</template>

<style scoped>
.rate-hint {
  margin-bottom: var(--bs-space-2);
}
</style>
