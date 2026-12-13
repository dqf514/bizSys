<script setup lang="ts">
/**
 * 门户 · 项目进度（模型中心 0.38.0）。
 *
 * 里程碑**只回门禁行**（`milestone != 0`），完整 WBS 不对外暴露；
 * 报价 / 工时 / 成本 / 费率 / 内部评审一律不下发。越权访问别人的项目后端报 `96009`。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { portalMcMilestones, portalMcProject } from '@/api/portal'
import type { PortalMcMilestone, PortalMcProject } from '@/api/types'
import BackButton from '@/components/common/BackButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'

defineOptions({ name: 'McProjectDetail' })

const NS = 'portal.portal.mc'

const { t } = useI18n()
const route = useRoute()

const loading = ref(false)
const project = ref<PortalMcProject | null>(null)
const milestones = ref<PortalMcMilestone[]>([])

const projectId = computed(() => Number(route.params.id))
const empty = computed(() => !loading.value && !milestones.value.length)

async function load() {
  if (!projectId.value) return
  loading.value = true
  try {
    const [p, ms] = await Promise.all([
      portalMcProject(projectId.value),
      portalMcMilestones(projectId.value),
    ])
    project.value = p
    milestones.value = ms.items ?? []
  } finally {
    loading.value = false
  }
}

onMounted(load)
watch(projectId, load)
</script>

<template>
  <div v-loading="loading" class="bs-page portal-mc-detail">
    <div class="bs-page-header">
      <h2 class="bs-page-title">{{ project?.name || t(`${NS}.project.detail`) }}</h2>
      <div class="bs-page-actions">
        <BackButton to="/portal/mc/projects" />
      </div>
    </div>

    <section v-if="project" class="bs-page-card portal-mc-summary">
      <div class="portal-mc-summary-row">
        <span class="portal-mc-label">{{ t(`${NS}.project.projectNo`) }}</span>
        <span class="portal-mc-value">{{ project.projectNo }}</span>
      </div>
      <div class="portal-mc-summary-row">
        <span class="portal-mc-label">{{ t('common.form.status') }}</span>
        <StatusTag :status="String(project.status)" :i18n-prefix="`${NS}.projectStatus`" />
      </div>
      <div class="portal-mc-summary-row">
        <span class="portal-mc-label">{{ t(`${NS}.project.progress`) }}</span>
        <el-progress
          v-if="project.progress != null"
          :percentage="Number(project.progress)"
          :stroke-width="6"
          class="portal-mc-summary-progress"
        />
        <span v-else>-</span>
      </div>
      <div class="portal-mc-summary-row">
        <span class="portal-mc-label">{{ t(`${NS}.project.startDate`) }}</span>
        <span class="portal-mc-value">{{ project.startDate || '-' }}</span>
      </div>
      <div class="portal-mc-summary-row">
        <span class="portal-mc-label">{{ t(`${NS}.project.endDate`) }}</span>
        <span class="portal-mc-value">{{ project.endDate || '-' }}</span>
      </div>
      <div class="portal-mc-summary-row">
        <span class="portal-mc-label">{{ t(`${NS}.project.currentRevision`) }}</span>
        <span class="portal-mc-value">{{ project.currentRevision || '-' }}</span>
      </div>
    </section>

    <section class="bs-page-card">
      <div class="portal-mc-section-title">{{ t(`${NS}.milestone.title`) }}</div>
      <el-empty v-if="empty" :description="t('portal.portal.empty')" />
      <div v-else class="portal-mc-milestones">
        <div v-for="m in milestones" :key="m.id" class="portal-mc-milestone">
          <div class="portal-mc-milestone-main">
            <span class="portal-mc-milestone-name">{{ m.name || '-' }}</span>
            <span class="portal-mc-milestone-code">
              {{ m.wbsCode || '-' }}
              <template v-if="m.phase"> · {{ m.phase }}</template>
            </span>
          </div>
          <div class="portal-mc-milestone-side">
            <StatusTag :status="String(m.status)" :i18n-prefix="`${NS}.milestoneStatus`" />
            <span class="portal-mc-milestone-date">
              {{ m.actualDate || m.endDate || '-' }}
            </span>
          </div>
          <el-progress
            v-if="m.progress != null"
            :percentage="Number(m.progress)"
            :stroke-width="6"
            class="portal-mc-milestone-progress"
          />
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.portal-mc-detail {
  gap: var(--bs-space-4);
}

.portal-mc-summary {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.portal-mc-summary-row {
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
  font-size: var(--bs-typography-font-size-sm);
}

.portal-mc-label {
  flex: 0 0 120px;
  color: var(--bs-color-fg-muted);
}

.portal-mc-value {
  color: var(--bs-color-fg-default);
}

.portal-mc-summary-progress {
  flex: 1;
  min-width: 0;
}

.portal-mc-section-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
  margin-bottom: var(--bs-space-3);
}

.portal-mc-milestones {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.portal-mc-milestone {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  padding-bottom: var(--bs-space-3);
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.portal-mc-milestone:last-child {
  padding-bottom: 0;
  border-bottom: none;
}

.portal-mc-milestone-main {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.portal-mc-milestone-name {
  font-weight: 500;
  color: var(--bs-color-fg-default);
}

.portal-mc-milestone-code {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.portal-mc-milestone-side {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-3);
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.portal-mc-milestone-date {
  color: var(--bs-color-fg-muted);
}

.portal-mc-milestone-progress {
  width: 100%;
}
</style>
