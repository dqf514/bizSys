<script setup lang="ts">
/**
 * 公开通行证（0.44.0）：**二维码里就是这条链接**，门岗 / 前台扫码直接看。
 *
 * 补的是既有缺口 —— 凭证二维码早就发出去了，但前端没有这条路由，扫出来会被
 * `guards.ts` 的门户登录分支挡到登录页。这里是**独立顶层路由**（不在门户壳里），
 * 数据走公开端点 `GET /portal/visits/{id}/pass?code=`（凭证码即持有凭证）。
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import { publicVisitPass } from '@/api/visitPublic'
import type { PublicVisitPass } from '@/api/types'

defineOptions({ name: 'VisitPublicPass' })

const { t } = useI18n()
const route = useRoute()

const loading = ref(false)
const pass = ref<PublicVisitPass | null>(null)
const invalid = ref(false)

const visitId = computed(() => Number(route.params.id))
const code = computed(() => String(route.query.code || ''))

async function load() {
  if (!visitId.value || !code.value) {
    invalid.value = true
    return
  }
  loading.value = true
  invalid.value = false
  try {
    pass.value = await publicVisitPass(visitId.value, code.value)
  } catch {
    pass.value = null
    invalid.value = true
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-loading="loading" class="vp-pass-page">
    <div class="vp-pass">
      <h1 class="vp-pass-title">{{ t('visitor.publicApply.pass.title') }}</h1>

      <section v-if="pass" class="vp-pass-card">
        <div class="vp-pass-name">{{ pass.visitorName }}</div>
        <div class="vp-pass-tip">{{ t('visitor.publicApply.pass.tip') }}</div>

        <div class="vp-pass-rows">
          <div class="vp-pass-row">
            <span class="vp-pass-label">{{ t('visitor.publicApply.my.credentialNo') }}</span>
            <span class="vp-pass-value">{{ pass.credentialNo }}</span>
          </div>
          <div class="vp-pass-row">
            <span class="vp-pass-label">{{ t('visitor.publicApply.success.visitNo') }}</span>
            <span class="vp-pass-value">{{ pass.visitNo }}</span>
          </div>
          <div class="vp-pass-row">
            <span class="vp-pass-label">{{ t('visitor.publicApply.apply.hostName') }}</span>
            <span class="vp-pass-value">{{ pass.hostName || '-' }}</span>
          </div>
          <div class="vp-pass-row">
            <span class="vp-pass-label">{{ t('visitor.publicApply.apply.zoneIds') }}</span>
            <span class="vp-pass-value">{{ pass.zoneNames || '-' }}</span>
          </div>
          <div class="vp-pass-row">
            <span class="vp-pass-label">{{ t('visitor.publicApply.my.validFrom') }}</span>
            <span class="vp-pass-value">{{ pass.validFrom }}</span>
          </div>
          <div class="vp-pass-row">
            <span class="vp-pass-label">{{ t('visitor.publicApply.my.validTo') }}</span>
            <span class="vp-pass-value">{{ pass.validTo }}</span>
          </div>
          <div v-if="pass.checkinAt" class="vp-pass-row">
            <span class="vp-pass-label">{{ t('visitor.publicApply.my.checkinAt') }}</span>
            <span class="vp-pass-value">{{ pass.checkinAt }}</span>
          </div>
          <div class="vp-pass-row">
            <span class="vp-pass-label">{{ t('visitor.visit.status') }}</span>
            <span class="vp-pass-value">
              <StatusTag :status="pass.status" i18n-prefix="visitor.credential.status" />
            </span>
          </div>
        </div>
      </section>

      <section v-else-if="!loading" class="vp-pass-card vp-pass-invalid">
        {{ t('visitor.publicApply.pass.invalid') }}
      </section>
    </div>
  </div>
</template>

<style scoped>
.vp-pass-page {
  min-height: 100vh;
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: var(--bs-layout-content-padding);
  padding-bottom: calc(var(--bs-layout-content-padding) + env(safe-area-inset-bottom));
  background: var(--bs-color-bg-app);
}

.vp-pass {
  width: 100%;
  max-width: var(--bs-layout-form-max-width);
  display: flex;
  flex-direction: column;
  gap: var(--bs-layout-section-gap);
}

.vp-pass-title {
  margin: 0;
  text-align: center;
  font-size: var(--bs-typography-font-size-lg);
  color: var(--bs-color-fg-default);
}

.vp-pass-card {
  padding: var(--bs-space-5);
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
  box-shadow: var(--bs-shadow-elevation1);
}

.vp-pass-name {
  text-align: center;
  font-size: var(--bs-typography-font-size-xxl);
  font-weight: 600;
  color: var(--bs-color-fg-default);
  word-break: break-all;
}

.vp-pass-tip {
  margin: var(--bs-space-1) 0 var(--bs-space-4);
  text-align: center;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.vp-pass-rows {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.vp-pass-row {
  display: flex;
  gap: var(--bs-space-3);
  align-items: baseline;
}

.vp-pass-label {
  flex: none;
  width: 96px;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}

.vp-pass-value {
  color: var(--bs-color-fg-default);
  word-break: break-all;
}

.vp-pass-invalid {
  text-align: center;
  color: var(--bs-color-fg-muted);
}
</style>
