<script setup lang="ts">
/**
 * 会议系统 SSO 入口中间页（bizSys → MeetingRoom 单向票据跳转）。
 *
 * 侧栏「流程与办公」分区的虚拟菜单指向本页：挂载即签发一次性票据并新窗口打开目标系统；
 * 弹窗被浏览器拦截时降级为手动按钮。票据 60s 一次性，重复进入会签新票（旧票自然过期）。
 * 设计见 docs/sso-meetingroom-design.md。
 */
import { onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ssoTicket } from '@/api/auth'
import { useAuthStore } from '@/stores/auth'

defineOptions({ name: 'MeetingRoomEnter' })

const { t } = useI18n()
const auth = useAuthStore()

type State = 'disabled' | 'loading' | 'opened' | 'blocked' | 'failed'
const state = ref<State>('loading')
const failMsg = ref('')

async function open() {
  if (!auth.ssoMeetingEnabled) {
    state.value = 'disabled'
    return
  }
  state.value = 'loading'
  failMsg.value = ''
  try {
    const res = await ssoTicket()
    const win = window.open(res.ssoUrl, '_blank', 'noopener')
    state.value = win ? 'opened' : 'blocked'
  } catch (e) {
    state.value = 'failed'
    failMsg.value = e instanceof Error ? e.message : String(e)
  }
}

onMounted(open)
</script>

<template>
  <div class="bs-page bs-page--scroll meeting-room-enter">
    <el-card shadow="never">
      <template #header>
        <span class="card-title">{{ t('common.meetingRoom.title') }}</span>
      </template>
      <div class="mr-state">
        <p v-if="state === 'disabled'">{{ t('common.meetingRoom.disabledDesc') }}</p>
        <p v-else-if="state === 'loading'">{{ t('common.meetingRoom.opening') }}</p>
        <template v-else>
          <p>{{ state === 'opened' ? t('common.meetingRoom.opened') : t('common.meetingRoom.blocked') }}</p>
          <p v-if="failMsg" class="mr-fail">{{ failMsg }}</p>
          <el-button type="primary" @click="open">
            {{ state === 'failed' ? t('common.meetingRoom.retry') : t('common.meetingRoom.openAgain') }}
          </el-button>
        </template>
      </div>
    </el-card>
  </div>
</template>

<style scoped>
.meeting-room-enter {
  min-height: 240px;
}

.mr-state {
  display: flex;
  flex-direction: column;
  gap: var(--bs-layout-section-gap, 12px);
  align-items: flex-start;
}

.mr-fail {
  color: var(--bs-color-danger, #d03050);
}
</style>