<script setup lang="ts">
/**
 * 门户 · 我的项目（模型中心 0.38.0）。
 *
 * 只渲染后端白名单出参（项目号 / 名称 / 状态 / 进度 / 起止 / 当前版次）——
 * 报价、工时、成本、费率、内部评审、客户与供应商主数据**永不下发**，
 * 前端也就无从展示。列表信封是 `{items, total}`（门户侧不分页）。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { portalMcProjects } from '@/api/portal'
import type { PortalMcProject } from '@/api/types'
import StatusTag from '@/components/common/StatusTag.vue'

defineOptions({ name: 'McProjectList' })

const NS = 'portal.portal.mc'

const { t } = useI18n()
const router = useRouter()

const loading = ref(false)
const items = ref<PortalMcProject[]>([])
const total = ref(0)

const empty = computed(() => !loading.value && !items.value.length)

async function load() {
  loading.value = true
  try {
    const data = await portalMcProjects()
    items.value = data.items ?? []
    total.value = data.total ?? items.value.length
  } finally {
    loading.value = false
  }
}

function goDetail(row: PortalMcProject) {
  router.push(`/portal/mc/projects/${row.id}`)
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="bs-page portal-mc">
    <div class="bs-page-header">
      <h2 class="bs-page-title">{{ t(`${NS}.project.title`) }}</h2>
      <span class="portal-mc-count">{{ t(`${NS}.project.count`, { n: total }) }}</span>
    </div>

    <el-empty v-if="empty" :description="t('portal.portal.empty')" />

    <div v-else class="portal-mc-list">
      <button
        v-for="row in items"
        :key="row.id"
        type="button"
        class="portal-mc-card"
        @click="goDetail(row)"
      >
        <div class="portal-mc-card-head">
          <span class="portal-mc-no">{{ row.projectNo }}</span>
          <StatusTag :status="String(row.status)" :i18n-prefix="`${NS}.projectStatus`" />
        </div>
        <div class="portal-mc-name">{{ row.name || '-' }}</div>
        <el-progress
          v-if="row.progress != null"
          :percentage="Number(row.progress)"
          :stroke-width="6"
          class="portal-mc-progress"
        />
        <div class="portal-mc-meta">
          <span>{{ t(`${NS}.project.startDate`) }}{{ row.startDate || '-' }}</span>
          <span>{{ t(`${NS}.project.endDate`) }}{{ row.endDate || '-' }}</span>
          <span>{{ t(`${NS}.project.currentRevision`) }}{{ row.currentRevision || '-' }}</span>
        </div>
      </button>
    </div>
  </div>
</template>

<style scoped>
.portal-mc {
  gap: var(--bs-space-4);
}

.portal-mc-count {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.portal-mc-list {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.portal-mc-card {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  width: 100%;
  text-align: left;
  cursor: pointer;
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  padding: var(--bs-space-4);
}

.portal-mc-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.portal-mc-no {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.portal-mc-name {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.portal-mc-progress {
  width: 100%;
}

.portal-mc-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-3);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
