import { download, http, request, toQuery } from './http'
import type {
  ListQuery,
  OaAttachmentFile,
  OaCatalogGroup,
  OaField,
  OaFlowDefOption,
  OaForm,
  OaFormScope,
  OaFormSection,
  OaPrintConfig,
  OaRecordSet,
  OaRecordValue,
  OaInstanceDetail,
  OaInstanceItem,
  OaResourceItem,
  OaResourceMeta,
  OaResourceType,
  OaStats,
  PageResult,
} from './types'

/* ---------- 用户侧 ---------- */

export function getOaAttachmentPolicy() {
  return request<{ maxMb: number; extensions: string[]; accept: string }>({
    url: '/oa/attachment-policy',
    method: 'get',
  })
}

export function uploadOaAttachment(file: File, imageOnly = false) {
  const data = new FormData()
  data.append('file', file)
  return request<OaAttachmentFile>({ url: '/oa/attachments', method: 'post', data, params: { imageOnly } })
}

export function deleteOaAttachment(id: number) {
  return request<void>({ url: `/oa/attachments/${id}`, method: 'delete' })
}

export function downloadOaAttachment(file: OaAttachmentFile) {
  return download({ url: `/oa/attachments/${file.id}`, method: 'get' }, file.name)
}

/**
 * 取 OA 附件的二进制内容（图片 / PDF 预览用）。
 *
 * 注意**不能**走 `request<T>`：`http.ts` 的响应拦截器对 `responseType: 'blob'`
 * 是**原样返回** axios response（不拆信封），而 `request<T>` 返回 `resp.data.data`
 * —— Blob 上没有 `.data`，结果恒为 `undefined`，调用方
 * `URL.createObjectURL(undefined)` 直接抛 TypeError，OA 附件预览 100% 打不开。
 */
export async function getOaAttachmentBlob(id: number): Promise<Blob> {
  const resp = await http.request<Blob>({
    url: `/oa/attachments/${id}`,
    method: 'get',
    responseType: 'blob',
  })
  return resp.data as Blob
}

export function listOaCatalog() {
  return request<OaCatalogGroup[]>({ url: '/oa/catalog', method: 'get' })
}

/* ---------- 资源控件检索 ---------- */

export function listOaResourceMeta() {
  return request<OaResourceMeta[]>({ url: '/oa/resources/meta', method: 'get' })
}

export function searchOaResources(
  rtype: OaResourceType,
  params: { q?: string; page?: number; size?: number; formKeys?: string[] | string },
) {
  return request<PageResult<OaResourceItem>>({
    url: `/oa/resources/${rtype}`,
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function getOaCalendarEvents(params: { formKeys?: string[]; includeRunning?: boolean }) {
  return request<{
    id: string
    instanceId: number
    title: string
    start: string
    end: string
    status: string
    formKey: string
    displayNo: string
  }[]>({
    url: '/oa/calendar-events',
    method: 'get',
    params: { formKeys: (params.formKeys ?? []).join(','), includeRunning: params.includeRunning },
  })
}

export function applyOa(formId: number, data: Record<string, unknown>) {
  return request<OaInstanceItem>({ url: '/oa/instances', method: 'post', data: { formId, data } })
}

/** 保存服务端草稿（FB202612150008 #8③）：id 传 = 更新自己的草稿，不传 = 新建 */
export function saveOaDraft(payload: { formId: number; data: Record<string, unknown>; id?: number | null }) {
  return request<OaInstanceItem>({
    url: '/oa/instances/draft',
    method: 'post',
    data: { formId: payload.formId, data: payload.data, id: payload.id ?? null },
  })
}

/** 提交草稿：完整校验后走流程（或直通），草稿行原地转正 */
export function submitOaDraft(id: number) {
  return request<OaInstanceItem>({ url: `/oa/instances/${id}/submit-draft`, method: 'post' })
}

/** 删除自己的草稿（回收站体系） */
export function deleteOaDraft(id: number) {
  return request<null>({ url: `/oa/instances/${id}`, method: 'delete' })
}

export function listMyOaInstances(params: ListQuery) {
  return request<PageResult<OaInstanceItem>>({
    url: '/oa/instances/my',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function myOaInstanceCounts() {
  return request<Record<string, number>>({ url: '/oa/instances/my/counts', method: 'get' })
}

export function exportMyOaInstances(params: { status?: string; q?: string }) {
  return download(
    { url: '/oa/instances/my/export', method: 'get', params: toQuery(params as Record<string, unknown>) },
    'oa_my_instances.xlsx',
  )
}

export function getOaInstance(id: number) {
  return request<OaInstanceDetail>({ url: `/oa/instances/${id}`, method: 'get' })
}

export function withdrawOaInstance(id: number) {
  return request<{ instanceId: number; status: string }>({
    url: `/oa/instances/${id}/withdraw`,
    method: 'post',
  })
}

/* ---------- 管理侧：表单设计 ---------- */

export interface OaFormPayload {
  key: string
  name: string
  category: string
  icon: string
  sort: number
  description: string
  fields: Partial<OaField>[]
  sections?: OaFormSection[]
  print?: OaPrintConfig
  flowDefinitionId: number | null
  /** E1：模板可见范围（空 = 全员可见） */
  scope?: OaFormScope | null
}

export function listOaForms() {
  return request<OaForm[]>({ url: '/oa/admin/forms', method: 'get' })
}

export function createOaForm(data: OaFormPayload) {
  return request<OaForm>({ url: '/oa/admin/forms', method: 'post', data })
}

export function updateOaForm(id: number, data: OaFormPayload) {
  return request<OaForm>({ url: `/oa/admin/forms/${id}`, method: 'put', data })
}

export function newOaFormVersion(id: number) {
  return request<OaForm>({ url: `/oa/admin/forms/${id}/new-version`, method: 'post' })
}

export function publishOaForm(id: number) {
  return request<OaForm>({ url: `/oa/admin/forms/${id}/publish`, method: 'post' })
}

export function disableOaForm(id: number) {
  return request<OaForm>({ url: `/oa/admin/forms/${id}/disable`, method: 'post' })
}

export function deleteOaForm(id: number) {
  return request<void>({ url: `/oa/admin/forms/${id}`, method: 'delete' })
}

export function bindLatestFlow(id: number) {
  return request<OaForm>({ url: `/oa/admin/forms/${id}/bind-latest-flow`, method: 'post' })
}

export function listOaFlowDefs() {
  return request<OaFlowDefOption[]>({ url: '/oa/admin/flow-defs', method: 'get' })
}

/* ---------- 管理侧：统计 / 干预 ---------- */

export function getOaAdminStats() {
  return request<OaStats>({ url: '/oa/admin/stats', method: 'get' })
}

export function listOaAdminInstances(params: ListQuery & { stuckDays?: number }) {
  // 关键词走 `q`（后端 `admin_instances` 已改用 `apply_list_filters`，统一 `q` + `filters[]`
  // + `range[]`；旧名 `keyword` 仅由 router 兼容转发，前端不再传）
  return request<PageResult<OaInstanceItem>>({
    url: '/oa/admin/instances',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function oaAdminInstanceCounts() {
  return request<Record<string, number>>({ url: '/oa/admin/instances/counts', method: 'get' })
}

export function terminateOaInstance(id: number, comment: string) {
  return request<{ instanceId: number; status: string }>({
    url: `/oa/admin/instances/${id}/terminate`,
    method: 'post',
    data: { comment },
  })
}

export function reassignOaInstance(id: number, taskId: number, toUserId: number, comment: string) {
  return request<{ instanceId: number; status: string }>({
    url: `/oa/admin/instances/${id}/reassign`,
    method: 'post',
    data: { taskId, toUserId, comment },
  })
}

export function restartOaInstance(id: number, seq: number, comment: string) {
  return request<{ instanceId: number; status: string; currentSeq: number }>({
    url: `/oa/admin/instances/${id}/restart`,
    method: 'post',
    data: { seq, comment },
  })
}

/* ---------- AI 表单预填（草稿，不落库） ---------- */

export interface OaPrefillResult {
  data: Record<string, unknown>
  filledKeys: string[]
  historyCount: number
}

export function aiPrefillOaForm(formId: number) {
  return request<OaPrefillResult>({ url: '/oa/ai-prefill', method: 'post', data: { formId } })
}

export function recognizeOaReceipt(attachmentId: number, fieldHints: string[] = []) {
  return request<{ fields: Record<string, unknown>; source: string; attachmentId: number }>({
    url: '/oa/ai-recognize-receipt',
    method: 'post',
    data: { attachmentId, fieldHints },
  })
}

/* ---------- 管理侧：AI 异常分析 / 催办 ---------- */

export interface OaAnomalyResult {
  stuck: {
    nodeName: string
    pending: { assigneeId: number; assigneeName: string; hours: number }[]
  }
  signals: string[]
  analysis: string
  suggestions: { type: string; text: string; userId?: number; userName?: string }[]
}

export function aiOaAnomaly(id: number) {
  return request<OaAnomalyResult>({ url: `/oa/admin/instances/${id}/ai-anomaly`, method: 'post' })
}

export function urgeOaInstance(id: number, comment = '') {
  return request<{ instanceId: number; urged: number }>({
    url: `/oa/admin/instances/${id}/urge`,
    method: 'post',
    data: { comment },
  })
}

/* ---------- B8 作业申请流程（叉车 / 吊装 / 高处 / 动火） ---------- */

/** 作业申请单据状态（与 OA 单据状态口径一致） */
export type WorkApplyStatus = 'running' | 'approved' | 'rejected' | 'withdrawn' | 'terminated'

/** 作业申请列表项（data 为从 form_data 抽取的关键字段摘要） */
export interface WorkApply {
  id: number
  displayNo: string
  formKey: string
  formName: string
  applicantId: number
  applicantName: string
  status: WorkApplyStatus | string
  statusText: string
  flowInstanceId: number
  createTime: string
  finishedAt: string
  data: {
    work_location?: string
    work_dept?: string
    work_content?: string
    risk_level?: string
    work_time?: string
  }
}

/** 作业申请模板（4 类作业许可） */
export interface WorkApplyCatalogItem {
  id: number
  key: string
  name: string
  description: string
  icon: string
  fields: OaField[]
  sections?: OaFormSection[]
  formVersion?: number
  flowDefinitionCode?: string
}

/** 作业申请审批时间线节点 */
export interface WorkApplyTimelineNode {
  action: string
  operatorName: string
  nodeName: string
  seq?: number
  comment: string
  payload?: Record<string, unknown> | null
  at: string
}

/** 作业申请详情（单据 + 表单结构 + 表单数据 + 时间线） */
export interface WorkApplyDetail extends WorkApply {
  schema: { fields?: OaField[]; sections?: OaFormSection[] }
  formData: Record<string, unknown>
  timeline: WorkApplyTimelineNode[]
}

/** 作业申请状态页签计数 */
export interface WorkApplyCounts {
  all: number
  running: number
  approved: number
  rejected: number
  withdrawn: number
  terminated: number
}

export function listWorkApplies(params: ListQuery) {
  return request<PageResult<WorkApply>>({
    url: '/oa/work-applies',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function workApplyCounts() {
  return request<WorkApplyCounts>({ url: '/oa/work-applies/counts', method: 'get' })
}

export function getWorkApply(id: number) {
  return request<WorkApplyDetail>({ url: `/oa/work-applies/${id}`, method: 'get' })
}

export function workApplyCatalog() {
  return request<WorkApplyCatalogItem[]>({ url: '/oa/work-apply-catalog', method: 'get' })
}

export function createWorkApply(formKey: string, data: Record<string, unknown>) {
  return request<{
    id: number
    displayNo: string
    formKey: string
    formName: string
    status: string
    flowInstanceId: number
  }>({ url: '/oa/work-applies', method: 'post', data: { formKey, data } })
}

export function cancelWorkApply(id: number) {
  return request<{ id: number; displayNo: string; status: string }>({
    url: `/oa/work-applies/${id}/cancel`,
    method: 'post',
  })
}


export interface OaRecordSetPayload {
  key: string
  name: string
  columns: { key: string; label: string; span?: number }[]
  dataScope: 'mixed' | 'company' | 'personal'
  status: 'enabled' | 'disabled'
}

export function listOaRecordSets() {
  return request<OaRecordSet[]>({ url: '/oa/record-sets', method: 'get' })
}

export function createOaRecordSet(data: OaRecordSetPayload) {
  return request<OaRecordSet>({ url: '/oa/record-sets', method: 'post', data })
}

export function updateOaRecordSet(id: number, data: OaRecordSetPayload) {
  return request<OaRecordSet>({ url: `/oa/record-sets/${id}`, method: 'put', data })
}

export function deleteOaRecordSet(id: number) {
  return request<void>({ url: `/oa/record-sets/${id}`, method: 'delete' })
}

export function getOaRecordSetRecords(key: string, includeCompany = true, includePersonal = true) {
  return request<{
    key: string
    name: string
    dataScope: 'mixed' | 'company' | 'personal'
    columns: OaRecordSet['columns']
    records: OaRecordValue[]
  }>({ url: `/oa/record-sets/${key}/records`, method: 'get', params: { includeCompany, includePersonal } })
}

export function saveOaRecord(key: string, value: OaRecordValue) {
  return request<OaRecordValue>({
    url: `/oa/record-sets/${key}/records`,
    method: 'post',
    data: { data: value.data, rowCode: value.rowCode ?? '' },
  })
}

export function deleteOaRecord(id: number) {
  return request<void>({ url: `/oa/record-sets/records/${id}`, method: 'delete' })
}
