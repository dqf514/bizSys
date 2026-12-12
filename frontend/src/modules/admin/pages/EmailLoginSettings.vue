<script setup lang="ts">
/**
 * B14：邮箱验证码登录 + 域名白名单自动注册。
 *
 * 开启后登录页出现「邮箱验证码」页签；白名单后缀的企业邮箱无需密码即可登录。
 * 未登记的邮箱在开启自动注册时「登录即注册」，建出来的账号挂 pending 角色（无部门、无权限），
 * 必须由管理员在「用户管理」里分配部门与角色后才能使用。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { getEmailLoginSettings, updateEmailLoginSettings } from '@/api/settings'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import PageHeader from '@/components/common/PageHeader.vue'

defineOptions({ name: 'EmailLoginSettings' })

const { t } = useI18n()
const auth = useAuthStore()
const branding = useBrandingStore()

/** 只读用户：能看到配置但不能改 */
const canEdit = computed(() => auth.hasPerm('admin:email_login:edit'))

const loading = ref(false)
const saving = ref(false)
const form = reactive({
  enabled: false,
  autoRegister: false,
  notifyAdmins: true,
  domains: [] as string[],
})

async function load() {
  loading.value = true
  try {
    const data = await getEmailLoginSettings()
    form.enabled = Boolean(data.enabled)
    form.autoRegister = Boolean(data.autoRegister)
    form.notifyAdmins = Boolean(data.notifyAdmins)
    form.domains = data.domains ?? []
  } catch {
    /* http 层已提示 */
  } finally {
    loading.value = false
  }
}

async function save() {
  if (form.enabled && form.domains.length === 0) {
    ElMessage.warning(t('admin.emailLogin.enabledNeedDomain'))
    return
  }
  saving.value = true
  try {
    const data = await updateEmailLoginSettings({
      enabled: form.enabled,
      autoRegister: form.autoRegister,
      notifyAdmins: form.notifyAdmins,
      domains: form.domains,
    })
    form.enabled = Boolean(data.enabled)
    form.autoRegister = Boolean(data.autoRegister)
    form.notifyAdmins = Boolean(data.notifyAdmins)
    form.domains = data.domains ?? []
    // 登录页按 branding.emailLoginEnabled 决定是否渲染邮箱页签，保存后刷新缓存
    await branding.load(true)
    ElMessage.success(t('admin.emailLogin.savedTip'))
  } catch {
    /* http 层已提示 */
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="bs-page bs-page--scroll" v-loading="loading">
    <PageHeader :title="t('admin.emailLogin.title')" />

    <el-alert
      type="info"
      :closable="false"
      :title="t('admin.emailLogin.intro')"
      class="intro-alert"
    />

    <el-card shadow="never" class="section-card">
      <template #header>
        <span class="card-title">{{ t('admin.emailLogin.title') }}</span>
      </template>

      <el-form label-position="top" class="settings-form">
        <el-form-item :label="t('admin.emailLogin.enabled')">
          <el-switch v-model="form.enabled" :disabled="!canEdit" />
        </el-form-item>

        <el-form-item :label="t('admin.emailLogin.domains')">
          <el-select
            v-model="form.domains"
            multiple
            filterable
            allow-create
            default-first-option
            :disabled="!canEdit"
            :placeholder="t('admin.emailLogin.domainPlaceholder')"
            class="domain-select"
          >
            <el-option v-for="d in form.domains" :key="d" :label="d" :value="d" />
          </el-select>
          <div class="field-tip">{{ t('admin.emailLogin.domainsTip') }}</div>
        </el-form-item>

        <el-form-item :label="t('admin.emailLogin.autoRegister')">
          <el-switch v-model="form.autoRegister" :disabled="!canEdit" />
          <div class="field-tip">{{ t('admin.emailLogin.autoRegisterTip') }}</div>
        </el-form-item>

        <el-form-item :label="t('admin.emailLogin.notifyAdmins')">
          <el-switch v-model="form.notifyAdmins" :disabled="!canEdit" />
          <div class="field-tip">{{ t('admin.emailLogin.notifyAdminsTip') }}</div>
        </el-form-item>

        <el-alert
          type="warning"
          :closable="false"
          :title="t('admin.emailLogin.pendingRole')"
          class="pending-alert"
        />
      </el-form>

      <div class="save-bar">
        <el-button
          v-permission="'admin:email_login:edit'"
          type="primary"
          :loading="saving"
          @click="save"
        >
          {{ t('admin.emailLogin.save') }}
        </el-button>
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.intro-alert {
  margin-bottom: var(--bs-space-3);
}

.card-title {
  font-weight: 600;
}

.section-card {
  margin-bottom: var(--bs-space-3);
}

.settings-form {
  max-width: var(--bs-layout-form-max-width);
}

.domain-select {
  width: 100%;
}

.field-tip {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs, 12px);
  line-height: 1.6;
}

.pending-alert {
  margin-bottom: var(--bs-space-3);
}

.save-bar {
  display: flex;
  justify-content: flex-end;
}
</style>
