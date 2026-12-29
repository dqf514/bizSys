<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useAuthStore } from '@/stores/auth'
import { request } from '@/api/http'

defineOptions({ name: 'StaffTrainingAuthPanel' })

const props = withDefaults(defineProps<{ userId?: number | null }>(), { userId: 0 })

const { t } = useI18n()
const auth = useAuthStore()
const NS = 'hr.learning.staffTab'

const trainings = ref<Record<string, unknown>[]>([])
const auths = ref<Record<string, unknown>[]>([])

async function load() {
  trainings.value = []
  auths.value = []
  if (!props.userId) return
  if (auth.hasPerm('hr:trainingRecord:list')) {
    try {
      const d = await request<{ items: Record<string, unknown>[] }>({
        url: '/hr/training-records',
        method: 'get',
        params: { userId: props.userId, page: 1, size: 50 },
      })
      trainings.value = d.items || []
    } catch {
      trainings.value = []
    }
  }
  if (auth.hasPerm('hr:authorization:list')) {
    try {
      const d = await request<{ items: Record<string, unknown>[] }>({
        url: '/hr/authorizations',
        method: 'get',
        params: { filters: { user_id: props.userId }, page: 1, size: 50 },
      })
      auths.value = d.items || []
    } catch {
      try {
        const d = await request<{ items: Record<string, unknown>[] }>({
          url: '/hr/authorizations',
          method: 'get',
          params: { 'filters[user_id]': props.userId, page: 1, size: 50 },
        })
        auths.value = d.items || []
      } catch {
        auths.value = []
      }
    }
  }
}

watch(() => props.userId, () => void load())
onMounted(() => void load())
</script>

<template>
  <section v-if="userId" class="staff-ta">
    <h4>{{ t(`${NS}.title`) }}</h4>
    <p v-if="!auth.hasPerm('hr:trainingRecord:list') && !auth.hasPerm('hr:authorization:list')" class="empty-tip">
      {{ t(`${NS}.noPermTip`) }}
    </p>
    <template v-if="auth.hasPerm('hr:trainingRecord:list')">
      <div class="sub-title">{{ t(`${NS}.trainingTitle`) }} ({{ trainings.length }})</div>
      <el-table :data="trainings" size="small" border>
        <el-table-column prop="recordNo" width="140" />
        <el-table-column prop="courseTitle" :label="t(`${NS}.courseCol`)" min-width="160" />
        <el-table-column prop="result" :label="t(`${NS}.resultCol`)" width="90" />
        <el-table-column prop="expireDate" :label="t(`${NS}.expireCol`)" width="110" />
      </el-table>
    </template>
    <template v-if="auth.hasPerm('hr:authorization:list')">
      <div class="sub-title">{{ t(`${NS}.authTitle`) }} ({{ auths.length }})</div>
      <el-table :data="auths" size="small" border>
        <el-table-column prop="authNo" width="150" />
        <el-table-column prop="authType" :label="t(`${NS}.typeCol`)" width="110" />
        <el-table-column prop="status" :label="t('common.form.status')" width="100" />
      </el-table>
    </template>
  </section>
</template>

<style scoped>
.staff-ta {
  margin-top: var(--bs-space-4);
  border-top: 1px solid var(--bs-color-border-subtle);
  padding-top: var(--bs-space-3);
}

.sub-title {
  margin: var(--bs-space-3) 0 var(--bs-space-2);
  font-weight: 600;
}

.empty-tip {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
