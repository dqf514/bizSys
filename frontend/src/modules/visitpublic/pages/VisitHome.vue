<script setup lang="ts">
/** 对外入口页：我要预约 / 查我的预约 + 本机记住的最近几张单（0.44.0）。 */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { clearRecentVisits, loadRecentVisits, type RecentVisit } from '../recentTokens'

defineOptions({ name: 'VisitPublicHome' })

const { t } = useI18n()
const router = useRouter()

const recent = ref<RecentVisit[]>([])

onMounted(() => {
  recent.value = loadRecentVisits()
})

function openRecent(item: RecentVisit) {
  router.push({ path: '/v/my', query: { token: item.token } })
}

function clearRecent() {
  clearRecentVisits()
  recent.value = []
}
</script>

<template>
  <div class="vp-home">
    <section class="vp-card vp-hero">
      <h1 class="vp-hero-title">{{ t('visitor.publicApply.home.title') }}</h1>
      <p class="vp-hero-sub">{{ t('visitor.publicApply.home.subtitle') }}</p>
      <el-button
        type="primary"
        size="large"
        class="vp-hero-btn"
        @click="router.push('/v/apply')"
      >
        {{ t('visitor.publicApply.home.apply') }}
      </el-button>
      <el-button size="large" class="vp-hero-btn" @click="router.push('/v/query')">
        {{ t('visitor.publicApply.home.query') }}
      </el-button>
      <el-button size="large" class="vp-hero-btn" @click="router.push('/v/freight')">
        {{ t('visitor.publicFreight.homeEntry') }}
      </el-button>
      <p class="vp-hero-tip">{{ t('visitor.publicApply.home.tip') }}</p>
    </section>

    <section v-if="recent.length" class="vp-card">
      <div class="vp-section-head">
        <span class="vp-section-title">{{ t('visitor.publicApply.my.title') }}</span>
        <el-button link type="primary" @click="clearRecent">
          {{ t('common.action.clear') }}
        </el-button>
      </div>
      <button
        v-for="item in recent"
        :key="item.visitNo"
        type="button"
        class="vp-recent-row"
        @click="openRecent(item)"
      >
        <span class="vp-recent-no">{{ item.visitNo }}</span>
        <span class="vp-recent-go">{{ t('visitor.publicApply.success.view') }}</span>
      </button>
    </section>
  </div>
</template>

<style scoped>
.vp-home {
  display: flex;
  flex-direction: column;
  gap: var(--bs-layout-section-gap);
}

.vp-card {
  padding: var(--bs-space-4);
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
}

.vp-hero {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
  text-align: center;
}

.vp-hero-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-xl);
  color: var(--bs-color-fg-default);
}

.vp-hero-sub {
  margin: 0;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}

.vp-hero-btn {
  width: 100%;
  min-height: 48px;
}

.vp-hero-tip {
  margin: 0;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.vp-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--bs-space-2);
}

.vp-section-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.vp-recent-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-3);
  width: 100%;
  min-height: 48px;
  padding: var(--bs-space-2) 0;
  background: transparent;
  border: none;
  border-top: 1px solid var(--bs-color-border-subtle);
  cursor: pointer;
  text-align: left;
}

.vp-recent-no {
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-md);
  word-break: break-all;
}

.vp-recent-go {
  flex: none;
  color: var(--bs-color-fg-link);
  font-size: var(--bs-typography-font-size-sm);
}
</style>
