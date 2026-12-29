import { request, toQuery } from './http'
import type { ListQuery, PageResult } from './types'

export function listTrainingCourses(params: ListQuery = {}) {
  return request<PageResult<Record<string, unknown>>>({
    url: '/hr/training-courses',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function createTrainingCourse(data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: '/hr/training-courses', method: 'post', data })
}

export function updateTrainingCourse(id: number, data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: `/hr/training-courses/${id}`, method: 'put', data })
}

export function deleteTrainingCourse(id: number) {
  return request<null>({ url: `/hr/training-courses/${id}`, method: 'delete' })
}

export function listTrainingRecords(params: Record<string, unknown> = {}) {
  return request<PageResult<Record<string, unknown>>>({
    url: '/hr/training-records',
    method: 'get',
    params: toQuery(params),
  })
}

export function trainingRecordCounts() {
  return request<Record<string, number>>({ url: '/hr/training-records/counts', method: 'get' })
}

export function createTrainingRecord(data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: '/hr/training-records', method: 'post', data })
}

export function updateTrainingRecord(id: number, data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: `/hr/training-records/${id}`, method: 'put', data })
}

export function confirmTrainingRecord(id: number) {
  return request<Record<string, unknown>>({ url: `/hr/training-records/${id}/confirm`, method: 'post' })
}

export function applyTrainingAuthorization(id: number) {
  return request<{ authId: number; authNo: string; authStatus: string; recordId: number }>({
    url: `/hr/training-records/${id}/apply-authorization`,
    method: 'post',
  })
}

export function getLearningMaterials(params: { q?: string; page?: number; size?: number }) {
  return request<{ items: Record<string, unknown>[]; total: number }>({
    url: '/hr/learning/materials',
    method: 'get',
    params,
  })
}

export function getLearningPreview(docId: number) {
  return request<Record<string, unknown>>({ url: `/hr/learning/preview/${docId}`, method: 'get' })
}

export function getLearningRecords(params: { userId?: number; page?: number; size?: number } = {}) {
  return request<PageResult<Record<string, unknown>>>({
    url: '/hr/learning/records',
    method: 'get',
    params: params as Record<string, unknown>,
  })
}

export function createLearningRecord(data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: '/hr/learning/records', method: 'post', data })
}

export function reviewLearningRecord(id: number, data: { action: 'confirm' | 'reject'; confirmedHours?: number; note?: string }) {
  return request<Record<string, unknown>>({ url: `/hr/learning/records/${id}/review`, method: 'post', data })
}

export function syncLearningToAi(data: { documentId: number; visibility?: string; visibleRoles?: string[] }) {
  return request<{ id: number; visibility: string; visibleRoles: string }>({
    url: '/hr/learning/ai-sync',
    method: 'post',
    data,
  })
}
