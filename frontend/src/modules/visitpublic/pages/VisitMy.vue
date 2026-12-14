<script setup lang="ts">
/**
 * 我的预约（0.44.0）：凭查询令牌看进度 / 通行二维码 / 取消。
 *
 * - 令牌只走查询参数（微信转发链接即入口），同时记进本机 `bs.visitTokens`；
 * - 二维码走 blob + `createObjectURL`（`<img src>` 直连带不上参数、也会被网关当静态资源），
 *   卸载时 revoke；
 * - 取消会**撤回审批实例**，被访人待办随之消失；已有人处理过则后端拒绝。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import StatusTag from '@/components/common/StatusTag.vue'
import { publicCancelVisit, publicMyVisit, publicVisitQr } from '@/api/visitPublic'
import type { PublicVisit } from '@/api/types'
import { rememberVisit } from '../recentTokens'

defineOptions({ name: 'VisitPublicMy' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const loading = ref(false)
const visit = ref<PublicVisit | null>(null)
const loadFailed = ref(false)
const qrUrl = ref('')
const cancelling = ref(false)

const token = computed(() => String(route.query.token || ''))

function revokeQr() {
  if (qrUrl.value) {
    URL.revokeObjectURL(qrUrl.value)
    qrUrl.value = ''
  }
}

async function loadQr() {
  revokeQr()
  if (!visit.value?.credentialNo) return
  try {
    const blob = await publicVisitQr(token.value)
    qrUrl.value = URL.createObjectURL(blob)
  } catch {
    /* 凭证尚未下发 / 已过期 —— 页面给「审批通过后生成」的空态 */
  }
}

async function load() {
  if (!token.value) {
    loadFailed.value = true
    return
  }
  loading.value = true
  loadFailed.value = false
  try {
    visit.value = await publicMyVisit(token.value)
    rememberVisit({ visitNo: visit.value.visitNo, token: token.value })
    await loadQr()
  } catch {
    visit.value = null
    loadFailed.value = true
  } finally {
    loading.value = false
  }
}

async function doCancel() {
  if (!visit.value || cancelling.value) return
  let remark = ''
  try {
    const res = await ElMessageBox.prompt(
      t('visitor.publicApply.my.cancelConfirm'),
      t('visitor.publicApply.my.cancel'),
      {
        confirmButtonText: t('common.action.confirm'),
        cancelButtonText: t('common.action.cancel'),
        inputPlaceholder: t('visitor.publicApply.my.cancelRemark'),
        inputValue: '',
        inputValidator: (v: string) => (v && v.length > 200 ? false : true),
      },
    )
    remark = res.value || ''
  } catch {
    return // 用户放弃
  }
  cancelling.value = true
  try {
    await publicCancelVisit(token.value, remark)
    ElMessage.success(t('visitor.publicApply.my.cancelDone'))
    await load()
  } catch {
    /* publicHttp 已提示（如「已有审批人处理」） */
  } finally {
    cancelling.value = false
  }
}

watch(token, () => {
  void load()
})

onMounted(load)

onBeforeUnmount(revokeQr)
</script>

<template>
  <div v-loading="loading" class="vp-my">
    <div class="vp-my-head">
      <h1 class="vp-page-title">{{ t('visitor.publicApply.my.title') }}</h1>
      <el-button link type="primary" :disabled="!token" @click="load">
        {{ t('visitor.publicApply.my.refresh') }}
      </el-button>
    </div>

    <section v-if="visit" class="vp-card">
      <div class="vp-status-row">
        <StatusTag :status="visit.status" i18n-prefix="visitor.visit.status" />
        <span class="vp-visit-no">{{ visit.visitNo }}</span>
      </div>

      <div class="vp-rows">
        <div class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.visitorName') }}</span>
          <span class="vp-value">{{ visit.visitorName }}</span>
        </div>
        <div class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.visitorCompany') }}</span>
          <span class="vp-value">{{ visit.visitorCompany || '-' }}</span>
        </div>
        <div class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.hostName') }}</span>
          <span class="vp-value">
            {{ visit.hostName || '-' }}
            <template v-if="visit.hostDeptName">({{ visit.hostDeptName }})</template>
          </span>
        </div>
        <div class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.planStart') }}</span>
          <span class="vp-value">{{ visit.planStart }}</span>
        </div>
        <div class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.planEnd') }}</span>
          <span class="vp-value">{{ visit.planEnd }}</span>
        </div>
        <div class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.zoneIds') }}</span>
          <span class="vp-value">{{ visit.zoneNames || '-' }}</span>
        </div>
        <div class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.purpose') }}</span>
          <span class="vp-value">{{ visit.purpose || '-' }}</span>
        </div>
        <div v-if="visit.idNo" class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.idNo') }}</span>
          <span class="vp-value">{{ visit.idNo }}</span>
        </div>
        <div v-if="visit.plateNo" class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.plateNo') }}</span>
          <span class="vp-value">{{ visit.plateNo }}</span>
        </div>
        <div v-if="visit.companionCount > 0" class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.apply.companionCount') }}</span>
          <span class="vp-value">
            {{ visit.companionCount }}
            <template v-if="visit.companionNames">({{ visit.companionNames }})</template>
          </span>
        </div>
        <div v-if="visit.checkinAt" class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.my.checkinAt') }}</span>
          <span class="vp-value">{{ visit.checkinAt }}</span>
        </div>
        <div v-if="visit.checkoutAt" class="vp-row">
          <span class="vp-label">{{ t('visitor.publicApply.my.checkoutAt') }}</span>
          <span class="vp-value">{{ visit.checkoutAt }}</span>
        </div>
      </div>

      <el-button
        v-if="visit.canCancel"
        class="vp-block-btn"
        :loading="cancelling"
        @click="doCancel"
      >
        {{ t('visitor.publicApply.my.cancel') }}
      </el-button>
    </section>

    <!-- 通行二维码：审批通过后才有 -->
    <section v-if="visit" class="vp-card vp-qr-card">
      <div class="vp-group-title">{{ t('visitor.publicApply.my.qr') }}</div>
      <template v-if="qrUrl">
        <img :src="qrUrl" class="vp-qr-image" :alt="t('visitor.publicApply.my.qr')" />
        <div class="vp-qr-tip">{{ t('visitor.publicApply.my.qrTip') }}</div>
        <div class="vp-qr-meta">
          <span>{{ t('visitor.publicApply.my.credentialNo') }}{{ t('common.format.colon') }}{{ visit.credentialNo }}</span>
          <span v-if="visit.credentialValidTo">
            {{ t('visitor.publicApply.my.validTo') }}{{ t('common.format.colon') }}{{ visit.credentialValidTo }}
          </span>
        </div>
      </template>
      <div v-else class="vp-qr-empty">{{ t('visitor.publicApply.my.qrEmpty') }}</div>
    </section>

    <!-- 办理进度：只渲染动作 / 节点 / 时间（后端不下发审批人与意见） -->
    <section v-if="visit" class="vp-card">
      <div class="vp-group-title">{{ t('visitor.publicApply.my.timeline') }}</div>
      <el-timeline v-if="visit.timeline?.length">
        <el-timeline-item
          v-for="(item, idx) in visit.timeline"
          :key="idx"
          :timestamp="item.at"
          placement="top"
        >
          <div class="vp-timeline-node">{{ item.nodeName || item.action }}</div>
        </el-timeline-item>
      </el-timeline>
      <div v-else class="vp-qr-empty">{{ t('visitor.publicApply.my.noTimeline') }}</div>
    </section>

    <section v-if="!visit && !loading" class="vp-card vp-empty">
      <div class="vp-qr-empty">{{ t('visitor.publicApply.my.empty') }}</div>
      <el-button type="primary" class="vp-block-btn" @click="router.push('/v/query')">
        {{ t('visitor.publicApply.query.title') }}
      </el-button>
      <el-button class="vp-block-btn" @click="router.push('/v')">
        {{ t('common.action.back') }}
      </el-button>
    </section>
  </div>
</template>

<style scoped>
.vp-my {
  display: flex;
  flex-direction: column;
  gap: var(--bs-layout-section-gap);
}

.vp-my-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.vp-page-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-lg);
  color: var(--bs-color-fg-default);
}

.vp-card {
  padding: var(--bs-space-4);
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
}

.vp-group-title {
  margin-bottom: var(--bs-space-3);
  font-size: var(--bs-typography-font-size-md);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.vp-status-row {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
}

.vp-visit-no {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
  word-break: break-all;
}

.vp-rows {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
}

.vp-row {
  display: flex;
  gap: var(--bs-space-3);
  align-items: baseline;
}

.vp-label {
  flex: none;
  width: 96px;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}

.vp-value {
  color: var(--bs-color-fg-default);
  word-break: break-all;
}

.vp-qr-card {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--bs-space-2);
  text-align: center;
}

.vp-qr-image {
  width: 220px;
  height: 220px;
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
}

.vp-qr-tip {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.vp-qr-meta {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.vp-qr-empty {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}

.vp-timeline-node {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.vp-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--bs-space-3);
}

.vp-block-btn {
  width: 100%;
  min-height: 48px;
}

@media (max-width: 767px) {
  .vp-label {
    width: 84px;
  }
}
</style>
