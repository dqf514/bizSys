<script setup lang="ts">
/**
 * B14：邮箱验证码自助注册后的「等待开通」页。
 *
 * 这类账号挂着 pending 角色、没有部门、也没有任何权限点（`user.pendingActivation`），
 * 路由守卫会把所有内部路径都重定向到本页；管理员分配部门与角色后点「刷新状态」即可进入系统。
 */
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import PageHeader from '@/components/common/PageHeader.vue'

defineOptions({ name: 'PendingActivation' })

const { t } = useI18n()
const auth = useAuthStore()
const router = useRouter()

const checking = ref(false)
const account = computed(() => auth.user?.email || auth.user?.username || '-')

async function refresh() {
  checking.value = true
  try {
    await auth.fetchMe()
    if (auth.user?.pendingActivation) {
      ElMessage.warning(t('auth.pending.stillPending'))
      return
    }
    await auth.refreshMenus()
    router.replace('/')
  } catch {
    /* http 层已提示 */
  } finally {
    checking.value = false
  }
}

async function logout() {
  await auth.doLogout()
  router.replace('/login')
}
</script>

<template>
  <div class="pending-page">
    <div class="pending-card">
      <PageHeader :title="t('auth.pending.title')" />
      <el-alert type="warning" :closable="false" :title="t('auth.pending.tip')" />
      <p class="pending-detail">{{ t('auth.pending.detail', { account }) }}</p>
      <div class="pending-account">
        <span class="pending-label">{{ t('auth.pending.account') }}</span>
        <span class="pending-value">{{ account }}</span>
      </div>
      <div class="pending-actions">
        <el-button @click="logout">{{ t('auth.pending.logout') }}</el-button>
        <el-button type="primary" :loading="checking" @click="refresh">
          {{ t('auth.pending.refresh') }}
        </el-button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.pending-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: var(--bs-space-6) var(--bs-space-4);
  background: var(--bs-color-bg-app);
}

.pending-card {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-4);
  width: 100%;
  max-width: var(--bs-layout-form-max-width);
  padding: var(--bs-space-8);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-bg-surface);
  box-shadow: var(--bs-shadow-elevation2);
}

.pending-detail {
  margin: 0;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
  line-height: 1.7;
}

.pending-account {
  display: flex;
  align-items: baseline;
  gap: var(--bs-space-2);
  padding: var(--bs-space-3);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-lighter);
}

.pending-label {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.pending-value {
  font-weight: 600;
  word-break: break-all;
}

.pending-actions {
  display: flex;
  justify-content: flex-end;
  gap: var(--bs-space-2);
}
</style>
