<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import type { OaField } from '@/api/types'
import { getOaCalendarEvents } from '@/api/oa'

interface CalendarEvent {
  id: string
  instanceId: number
  title: string
  start: string
  end: string
  status: string
  formKey: string
  displayNo: string
}

const props = defineProps<{ field: OaField }>()
const { t } = useI18n()
const loading = ref(false)
const events = ref<CalendarEvent[]>([])
const selectedDate = ref(new Date())
const selectedDay = computed(() => {
  const date = selectedDate.value
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`
})
const dayEvents = computed(() => events.value.filter((event) => event.start <= selectedDay.value && event.end >= selectedDay.value))

function eventsFor(day: string) {
  return events.value.filter((event) => event.start <= day && event.end >= day)
}

onMounted(async () => {
  loading.value = true
  try {
    events.value = await getOaCalendarEvents({
      formKeys: (props.field.props?.formKeys as string[] | undefined) ?? ['auto'],
      includeRunning: props.field.props?.includeRunning === true,
    })
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <div class="leave-calendar-field" v-loading="loading">
    <el-calendar v-model="selectedDate">
      <template #date-cell="{ data }">
        <div class="calendar-cell">
          <span>{{ Number(data.day.slice(-2)) }}</span>
          <span v-if="eventsFor(data.day).length" class="calendar-count">{{ eventsFor(data.day).length }}</span>
        </div>
      </template>
    </el-calendar>
    <div class="calendar-events">
      <div class="calendar-events-title">{{ t('oa.form.calendarEvents', { date: selectedDay }) }}</div>
      <el-empty v-if="!dayEvents.length" :description="t('oa.form.calendarEmpty')" :image-size="48" />
      <div v-for="event in dayEvents" :key="event.id" class="calendar-event">
        <el-tag size="small" :type="event.status === 'approved' ? 'success' : 'warning'">
          {{ t(`oa.status.${event.status}`) }}
        </el-tag>
        <span>{{ event.title }}</span>
        <span class="calendar-no">{{ event.displayNo }}</span>
      </div>
    </div>
  </div>
</template>

<style scoped>
.leave-calendar-field {
  width: 100%;
  min-width: 0;
}

.calendar-cell {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 var(--bs-space-1);
}

.calendar-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-brand-primary);
  color: var(--bs-color-fg-inverse);
  font-size: var(--bs-typography-font-size-xs);
}

.calendar-events {
  margin-top: var(--bs-space-3);
  border-top: 1px solid var(--bs-color-border-subtle);
  padding-top: var(--bs-space-2);
}

.calendar-events-title {
  font-weight: 600;
  margin-bottom: var(--bs-space-2);
}

.calendar-event {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  padding: var(--bs-space-2) 0;
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.calendar-no {
  margin-left: auto;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
