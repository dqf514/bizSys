<script setup lang="ts">
/**
 * 关联记录区（0.82.0 抽为共享组件）：分组陈列一条记录的关联数据。
 *
 * 数据源是通用端点 `GET /modelcenter/related`（见 `related.ts`；各域 resolver 登记）。
 * 分组文案 = `common.ledger.relGroup_<key>`，缺键回落 key 本身；
 * 条目 = 标题（有 link 渲染为深链按钮）+ 副标题 + 状态标签（StatusTag，prefix 随条目）。
 *
 * 消费方：`LedgerPage` 详情态、`RowDetailDrawer`（计量等自定义列表页）。
 * 0.73.0 列表查看统一范式的组成部分 —— 新增功能要求关联内容在此陈列。
 */
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import StatusTag from '@/components/common/StatusTag.vue'
import type { RelatedGroup } from './related'

defineOptions({ name: 'RelatedRecords' })

const props = defineProps<{ groups: RelatedGroup[] }>()

const emit = defineEmits<{ (e: 'goto', link: string): void }>()

const { t, te } = useI18n()
const router = useRouter()

function groupLabel(key: string): string {
  const k = `common.ledger.relGroup_${key}`
  return te(k) ? t(k) : key
}

function goto(link: string) {
  emit('goto', link)
  void router.push(link)
}
</script>

<template>
  <div v-if="props.groups.length" class="related-records">
    <div class="related-records-title">{{ t('common.ledger.related') }}</div>
    <div v-for="g in props.groups" :key="g.key" class="related-group">
      <div class="related-group-title">
        {{ groupLabel(g.key) }}
        <span class="bs-tab-count">({{ g.items.length }})</span>
      </div>
      <div v-for="(item, idx) in g.items" :key="idx" class="related-item">
        <el-button v-if="item.link" link type="primary" @click="goto(item.link as string)">
          {{ item.title }}
        </el-button>
        <span v-else class="related-item-title">{{ item.title }}</span>
        <span v-if="item.subtitle" class="related-item-sub">{{ item.subtitle }}</span>
        <StatusTag
          v-if="item.status"
          :status="item.status"
          :i18n-prefix="item.statusPrefix || 'common.status'"
        />
      </div>
    </div>
  </div>
</template>

<style scoped>
.related-records {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-1);
  margin-top: var(--bs-space-2);
  padding: var(--bs-space-2) var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.related-records-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.related-group + .related-group {
  margin-top: var(--bs-space-1);
  padding-top: var(--bs-space-1);
  border-top: 1px solid var(--bs-color-border-subtle);
}

.related-group-title {
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  letter-spacing: 0.04em;
  color: var(--bs-color-fg-muted);
}

.related-item {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  padding: 2px 0;
}

.related-item-title {
  color: var(--bs-color-fg-default);
  font-weight: 600;
}

.related-item-sub {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
