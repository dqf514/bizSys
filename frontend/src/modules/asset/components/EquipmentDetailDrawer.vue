<script setup lang="ts">
/**
 * 设备详情抽屉（B6）。
 *
 * 从 `asset/pages/EquipmentList.vue` 抽出：设备基本信息 + 能耗明细 + 预警明细。
 * 加载与显隐仍由父组件驱动（`v-model:visible` + `loading` + `detail`）。
 *
 * 0.76.0 列表查看统一：相关内容按 Tab 陈列（基本信息 / 能耗记录 / 预警，带计数徽标），
 * 与往来单位抽屉同一范式；明细数据随详情一次下发，无需按 Tab 懒加载。
 */
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import DangerZone from '@/components/common/DangerZone.vue'
import { deleteEquipment } from '@/api/asset'
import type { EquipmentDetail } from '@/api/asset'

defineOptions({ name: 'EquipmentDetailDrawer' })

const props = defineProps<{
  visible: boolean
  loading: boolean
  detail: EquipmentDetail | null
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'deleted'): void
}>()

const { t } = useI18n()

const visible = computed({
  get: () => props.visible,
  set: (v: boolean) => emit('update:visible', v),
})

/** 当前 Tab（0.76.0：相关内容平铺陈列） */
const activeTab = ref('basic')
</script>

<template>
  <el-drawer v-model="visible" size="var(--bs-layout-drawer-lg)">
    <template #header>
      <div class="drawer-header">
        <span class="drawer-title">{{
          props.detail?.equipmentNo || t('asset.equipment.detailTitle')
        }}</span>
        <StatusTag
          v-if="props.detail"
          :status="props.detail.status"
          i18n-prefix="asset.equipment.statusOptions"
        />
      </div>
    </template>
    <div v-loading="props.loading" class="drawer-body">
      <template v-if="props.detail">
        <el-tabs v-model="activeTab">
          <el-tab-pane name="basic">
            <template #label>{{ t('asset.equipment.detail.basicInfo') }}</template>
            <el-descriptions :column="2" border size="small">
              <el-descriptions-item :label="t('asset.equipment.name')">
                {{ props.detail.name }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.category')">
                {{ props.detail.categoryText || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.model')">
                {{ props.detail.model || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.spec')">
                {{ props.detail.spec || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.workshop')">
                {{ props.detail.workshop || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.location')">
                {{ props.detail.location || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.vendor')">
                {{ props.detail.vendorName || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.dept')">
                {{ props.detail.deptName || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.owner')">
                {{ props.detail.ownerName || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.purchaseDate')">
                {{ props.detail.purchaseDate || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.commissionDate')">
                {{ props.detail.commissionDate || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.originalValue')">
                {{ props.detail.originalValue ?? '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.runHours')">
                {{ props.detail.runHours ?? '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.maintainCycleDays')">
                {{ props.detail.maintainCycleDays }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.lastMaintainDate')">
                {{ props.detail.lastMaintainDate || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('asset.equipment.nextMaintainDate')">
                {{ props.detail.nextMaintainDate || '-' }}
              </el-descriptions-item>
              <el-descriptions-item :label="t('common.form.remark')" :span="2">
                {{ props.detail.remark || '-' }}
              </el-descriptions-item>
            </el-descriptions>
          </el-tab-pane>

          <el-tab-pane name="metrics">
            <template #label>
              {{ t('asset.equipment.detail.metrics') }}
              <span v-if="props.detail.metrics?.length" class="bs-tab-count">
                ({{ props.detail.metrics.length }})
              </span>
            </template>
            <el-table :data="props.detail.metrics ?? []" border stripe size="small">
              <el-table-column
                :label="t('asset.equipment.metric.statDate')"
                prop="statDate"
                width="110"
              />
              <el-table-column :label="t('asset.equipment.metric.shift')" prop="shiftText" width="90" />
              <el-table-column
                :label="t('asset.equipment.metric.runHours')"
                prop="runHours"
                width="100"
                align="right"
              />
              <el-table-column
                :label="t('asset.equipment.metric.energy')"
                prop="energy"
                width="110"
                align="right"
              />
              <el-table-column
                :label="t('asset.equipment.metric.outputQty')"
                prop="outputQty"
                min-width="90"
                align="right"
              />
            </el-table>
          </el-tab-pane>

          <el-tab-pane name="alerts">
            <template #label>
              {{ t('asset.equipment.detail.alerts') }}
              <span v-if="props.detail.alerts?.length" class="bs-tab-count">
                ({{ props.detail.alerts.length }})
              </span>
            </template>
            <el-table :data="props.detail.alerts ?? []" border stripe size="small">
              <el-table-column
                :label="t('asset.equipment.alert.alertNo')"
                prop="alertNo"
                width="140"
              />
              <el-table-column
                :label="t('asset.equipment.alert.ruleType')"
                prop="ruleTypeText"
                width="120"
              />
              <el-table-column :label="t('asset.equipment.alert.level')" prop="levelText" width="90" />
              <el-table-column :label="t('asset.equipment.alert.status')" prop="statusText" width="90" />
              <el-table-column
                :label="t('asset.equipment.alert.triggeredAt')"
                prop="triggeredAt"
                min-width="150"
              />
            </el-table>
          </el-tab-pane>
        </el-tabs>
      </template>
    </div>

    <template #footer>
      <DangerZone
        v-if="props.detail"
        v-permission="'asset:equipment:delete'"
        :title="props.detail.equipmentNo"
        :remove="() => deleteEquipment(props.detail!.id)"
        @done="emit('deleted')"
      />
    </template>
  </el-drawer>
</template>

<style scoped>
.drawer-header {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.drawer-title {
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}
</style>
