import { request, toQuery } from './http'
import { createLedgerApi } from './ledger'
import type {
  DetectionTaskRow,
  ImpactTraceRow,
  InstallRecordRow,
  ModificationOrderRow,
  PageResult,
} from './types'

export function listDetectionTasks(params: Record<string, unknown> = {}): Promise<PageResult<DetectionTaskRow>> {
  return request({ url: '/asset/detection-tasks', method: 'get', params: toQuery(params) })
}

export function getDetectionCounts(): Promise<Record<string, number>> {
  return request({ url: '/asset/detection-tasks/counts', method: 'get' })
}

export function createDetectionTask(payload: Record<string, unknown>): Promise<DetectionTaskRow> {
  return request({ url: '/asset/detection-tasks', method: 'post', data: payload })
}

export function registerDetectionReport(id: number, reportNo: string): Promise<DetectionTaskRow> {
  return request({ url: `/asset/detection-tasks/${id}/report`, method: 'post', data: { reportNo } })
}

export function deleteDetectionTask(id: number): Promise<{ id: number; deleted: boolean }> {
  return request({ url: `/asset/detection-tasks/${id}`, method: 'delete' })
}

export function listUsableResources(project = ''): Promise<{ items: Array<Record<string, unknown>> }> {
  return request({ url: '/asset/usable-resources', method: 'get', params: { project } })
}

export function listImpactTraces(params: Record<string, unknown> = {}): Promise<PageResult<ImpactTraceRow>> {
  return request({ url: '/asset/impact-traces', method: 'get', params: toQuery(params) })
}

export function getImpactCounts(): Promise<Record<string, number>> {
  return request({ url: '/asset/impact-traces/counts', method: 'get' })
}

export function createImpactTrace(payload: Record<string, unknown>): Promise<ImpactTraceRow> {
  return request({ url: '/asset/impact-traces', method: 'post', data: payload })
}

export function getImpactTrace(id: number): Promise<ImpactTraceRow> {
  return request({ url: `/asset/impact-traces/${id}`, method: 'get' })
}

export function closeImpactTrace(
  id: number,
  payload: { conclusion: string; affectedReports?: string; remark?: string },
): Promise<ImpactTraceRow> {
  return request({ url: `/asset/impact-traces/${id}/close`, method: 'post', data: payload })
}

export function getEvidenceManifest(resourceId: number): Promise<Record<string, unknown>> {
  return request({ url: `/asset/evidence/${resourceId}`, method: 'get' })
}

export const installApi = createLedgerApi<InstallRecordRow>('/asset/install-records', 'install-records')
export const modificationApi = createLedgerApi<ModificationOrderRow>(
  '/asset/modification-orders',
  'modification-orders',
)
