<script setup lang="ts">
/**
 * 资产生命周期（0.47.0）：安装验证 IQ/OQ/PQ + 改装单。
 */
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import { installApi, modificationApi } from '@/api/compliance'

defineOptions({ name: 'MetrologyLifecycleList' })

const NS = 'asset.metrologyLifecycle'
const { t } = useI18n()
const tab = ref<'install' | 'modification'>('install')
</script>

<template>
  <div class="bs-page bs-page--fill">
    <el-tabs v-model="tab" class="life-tabs">
      <el-tab-pane :label="t(`${NS}.tabInstall`)" name="install">
        <LedgerPage
          :ns="`${NS}.install`"
          :api="installApi"
          perm-prefix="asset:metrologyLifecycle"
          :columns="[
            { prop: 'installNo', minWidth: 150 },
            { prop: 'resourceCode', minWidth: 190, showOverflowTooltip: true },
            { prop: 'resourceName', minWidth: 160, showOverflowTooltip: true },
            { prop: 'stage', width: 80 },
            { prop: 'planDate', width: 115 },
            { prop: 'executeDate', width: 115 },
            { prop: 'status', width: 100, slot: 'status' },
            { prop: 'reportNo', minWidth: 150, showOverflowTooltip: true },
            { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
          ]"
          doc-no-prop="installNo"
          :system-fields="['install_no']"
        >
          <template #status="{ row }">
            <el-tag size="small" :type="row.status === 'pass' ? 'success' : row.status === 'fail' ? 'danger' : 'info'">
              {{ t(`${NS}.install.status.${row.status}`) }}
            </el-tag>
          </template>
        </LedgerPage>
      </el-tab-pane>
      <el-tab-pane :label="t(`${NS}.tabModification`)" name="modification">
        <LedgerPage
          :ns="`${NS}.modification`"
          :api="modificationApi"
          perm-prefix="asset:metrologyLifecycle"
          :columns="[
            { prop: 'modNo', minWidth: 140 },
            { prop: 'resourceCode', minWidth: 190, showOverflowTooltip: true },
            { prop: 'resourceName', minWidth: 160, showOverflowTooltip: true },
            { prop: 'reason', minWidth: 220, showOverflowTooltip: true },
            { prop: 'planDate', width: 115 },
            { prop: 'completeDate', width: 115 },
            { prop: 'status', width: 100, slot: 'status' },
            { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
          ]"
          :locked-states="['done', 'cancelled']"
          doc-no-prop="modNo"
          :system-fields="['mod_no']"
        >
          <template #status="{ row }">
            <el-tag size="small" :type="row.status === 'done' ? 'success' : row.status === 'cancelled' ? 'info' : row.status === 'doing' ? 'warning' : 'info'">
              {{ t(`${NS}.modification.status.${row.status}`) }}
            </el-tag>
          </template>
        </LedgerPage>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<style scoped>
.life-tabs {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
</style>
