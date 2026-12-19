<script setup lang="ts">
/**
 * 通用行详情抽屉（0.82.0，列表查看统一）：自定义列表页（计量五页等）共用的
 * 「首列点击 → 查看」载体。
 *
 * - **基本信息**由页面列定义生成（`labelKey`/`label` → 标签，`prop` → 值；
 *   有 `formatter` 用 formatter）；`status` 列经 `statusPrefix` 渲染 StatusTag；
 * - **关联区**走通用端点 `GET /modelcenter/related`（`relatedKind` 未登记 / 无数据时不渲染）；
 * - 插槽列在抽屉里回落原始值（自定义渲染属于列表场景，抽屉只求可读）。
 *
 * 行数据即列表行（宽表行已含展示字段），**不需要后端详情端点**；需要更多字段或
 * 关联 Tab 的对象请走各自的专用抽屉（参照 CustomerDetailDrawer）。
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import RelatedRecords from './RelatedRecords.vue'
import { fetchRelated, type RelatedGroup } from './related'
import type { ListColumn } from '@/components/list/types'

defineOptions({ name: 'RowDetailDrawer' })

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    /** 列表行对象（页面行类型无索引签名，这里收 object、内部按 Record 取值） */
    row: object | null
    /** 页面列定义（决定展示哪些字段与标签） */
    columns: ListColumn[]
    /** 抽屉标题回落值（默认取首列值 → common.action.detail） */
    title?: string
    /** status 列的 StatusTag i18n 前缀（如 asset.metrologyInstrument.status） */
    statusPrefix?: string
    /** 关联记录资源码（GET /modelcenter/related 的 kind） */
    relatedKind?: string
  }>(),
  { title: '', statusPrefix: '', relatedKind: '', row: null },
)

const emit = defineEmits<{ (e: 'update:modelValue', v: boolean): void }>()

const { t, te } = useI18n()

const relatedGroups = ref<RelatedGroup[]>([])

function rowRecord(): Record<string, unknown> | null {
  return (props.row as Record<string, unknown> | null) ?? null
}

function colLabel(col: ListColumn): string {
  if (col.labelKey && te(col.labelKey)) return t(col.labelKey)
  return String(col.label ?? col.prop ?? '')
}

function cellValue(col: ListColumn): string {
  const row = rowRecord()
  if (!row) return '-'
  if (col.formatter) return col.formatter(row) || '-'
  const v = row[col.prop]
  if (v === null || v === undefined || v === '') return '-'
  return String(v)
}

/** 标题：首列值（单号/名称 = 对象身份）→ title 回落 → 通用「详情」 */
const drawerTitle = computed(() => {
  const first = props.columns[0]
  const row = rowRecord()
  const v = first && row ? row[first.prop] : ''
  return String(v || '') || props.title || t('common.action.detail')
})

watch(
  () => [props.modelValue, props.row],
  ([visible]) => {
    if (!visible) return
    relatedGroups.value = []
    const id = Number(rowRecord()?.id ?? 0)
    if (props.relatedKind && Number.isInteger(id) && id > 0) {
      void fetchRelated(props.relatedKind, id).then((groups) => {
        relatedGroups.value = groups
      })
    }
  },
)
</script>

<template>
  <el-drawer
    :model-value="props.modelValue"
    :title="drawerTitle"
    size="var(--bs-layout-drawer-lg)"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-if="props.row" class="row-detail-body">
      <el-descriptions :column="2" border size="small">
        <el-descriptions-item v-for="col in props.columns" :key="col.prop" :label="colLabel(col)">
          <StatusTag
            v-if="col.prop === 'status' && props.statusPrefix"
            :status="String(rowRecord()?.[col.prop] ?? '')"
            :i18n-prefix="props.statusPrefix"
          />
          <template v-else>{{ cellValue(col) }}</template>
        </el-descriptions-item>
      </el-descriptions>
      <RelatedRecords :groups="relatedGroups" @goto="emit('update:modelValue', false)" />
    </div>
  </el-drawer>
</template>

<style scoped>
.row-detail-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}
</style>
