<script setup lang="ts">
/**
 * 门户 · 发运单（模型中心 0.38.0）。
 *
 * 只下发白名单字段（单号 / 项目 / 计划·实际发运日 / 承运 / 运单号 / 数量·重量·件数 /
 * 签收日·签收人 / 状态）；**已作废的发运单不下发**。`projectId` 可选，且必须是本单位的项目
 * （别人的项目后端报 `96009`）。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { portalMcShipments } from '@/api/portal'
import type { PortalMcShipment } from '@/api/types'
import { statusTag } from '@/components/ledger/util'

defineOptions({ name: 'McShipmentList' })

const NS = 'portal.portal.mc'

const { t } = useI18n()
const route = useRoute()

const loading = ref(false)
const items = ref<PortalMcShipment[]>([])
const total = ref(0)

const projectId = computed(() => {
  const raw = route.query.projectId
  const n = Number(Array.isArray(raw) ? raw[0] : raw)
  return Number.isFinite(n) && n > 0 ? n : undefined
})
const empty = computed(() => !loading.value && !items.value.length)

async function load() {
  loading.value = true
  try {
    const data = await portalMcShipments(projectId.value)
    items.value = data.items ?? []
    total.value = data.total ?? items.value.length
  } finally {
    loading.value = false
  }
}

onMounted(load)
watch(projectId, load)
</script>

<template>
  <div v-loading="loading" class="bs-page portal-mc-ship">
    <div class="bs-page-header">
      <h2 class="bs-page-title">{{ t(`${NS}.shipment.title`) }}</h2>
      <span class="portal-mc-ship-count">{{ t(`${NS}.shipment.count`, { n: total }) }}</span>
    </div>

    <el-empty v-if="empty" :description="t('portal.portal.empty')" />

    <div v-else class="portal-mc-ship-list">
      <article v-for="row in items" :key="row.id" class="portal-mc-ship-card">
        <div class="portal-mc-ship-head">
          <span class="portal-mc-ship-no">{{ row.shipmentNo }}</span>
          <el-tag :type="statusTag(String(row.status))" size="small" effect="light" round>
            {{ row.statusText || row.status }}
          </el-tag>
        </div>

        <div class="portal-mc-ship-grid">
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.projectNo`) }}</span>
            <span class="portal-mc-ship-value">{{ row.projectNo || '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.planDate`) }}</span>
            <span class="portal-mc-ship-value">{{ row.planDate || '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.shipDate`) }}</span>
            <span class="portal-mc-ship-value">{{ row.shipDate || '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.carrier`) }}</span>
            <span class="portal-mc-ship-value">{{ row.carrier || '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.trackingNo`) }}</span>
            <span class="portal-mc-ship-value">{{ row.trackingNo || '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.qty`) }}</span>
            <span class="portal-mc-ship-value">{{ row.qty ?? '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.weight`) }}</span>
            <span class="portal-mc-ship-value">{{ row.weight ?? '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.packageCount`) }}</span>
            <span class="portal-mc-ship-value">{{ row.packageCount ?? '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.address`) }}</span>
            <span class="portal-mc-ship-value">{{ row.address || '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.contact`) }}</span>
            <span class="portal-mc-ship-value">
              {{ row.contact || '-' }}
              <template v-if="row.contactPhone"> / {{ row.contactPhone }}</template>
            </span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.signDate`) }}</span>
            <span class="portal-mc-ship-value">{{ row.signDate || '-' }}</span>
          </div>
          <div class="portal-mc-ship-cell">
            <span class="portal-mc-ship-label">{{ t(`${NS}.shipment.signer`) }}</span>
            <span class="portal-mc-ship-value">{{ row.signer || '-' }}</span>
          </div>
        </div>
      </article>
    </div>
  </div>
</template>

<style scoped>
.portal-mc-ship {
  gap: var(--bs-space-4);
}

.portal-mc-ship-count {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.portal-mc-ship-list {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.portal-mc-ship-card {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  padding: var(--bs-space-4);
}

.portal-mc-ship-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.portal-mc-ship-no {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.portal-mc-ship-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: var(--bs-space-3);
}

.portal-mc-ship-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.portal-mc-ship-label {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.portal-mc-ship-value {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-default);
  word-break: break-all;
}
</style>
