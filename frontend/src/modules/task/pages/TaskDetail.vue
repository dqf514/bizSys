<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import TaskDetailPanel from '../components/TaskDetailPanel.vue'
import ObjectPageHeader from '@/components/common/ObjectPageHeader.vue'
import type { Task } from '@/api/types'

defineOptions({ name: 'TaskDetail' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const taskId = computed(() => Number(route.params.id) || 0)
const loaded = ref<Task | null>(null)

function onRemoved() {
  router.push('/task/tasks')
}
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <ObjectPageHeader
      :title="loaded?.taskName || t('task.task.detail')"
      :status="loaded?.status"
      status-prefix="task.task.status"
      back-to="/task/tasks"
    >
      <template #meta>
        <span v-if="loaded?.taskNo" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('task.task.taskNo') }}</span>
          <span class="obj-meta-value">{{ loaded.taskNo }}</span>
        </span>
        <span v-if="loaded?.customerName" class="obj-meta-item">
          <span class="obj-meta-label">{{ t('task.task.customerName') }}</span>
          <span class="obj-meta-value">{{ loaded.customerName }}</span>
        </span>
      </template>
    </ObjectPageHeader>
    <div class="bs-page-card">
      <TaskDetailPanel :task-id="taskId" @loaded="loaded = $event" @removed="onRemoved" />
    </div>
  </div>
</template>
