/**
 * 用户反馈 / 产品建议 BBS（B13）客户端。
 *
 * 端点前缀 `/feedback`（后端 `app/modules/feedback/router.py`）。
 * 权限口径：提交 / 查看 / 附议 / 补充说明**仅需登录**；定级流转 `feedback:triage:edit`；
 * 开发者答复 `feedback:reply:create`；内部备注 `feedback:internal:view`；删除任意反馈
 * `feedback:item:delete`。**前端不判断权限**，一律按后端返回的 `canTriage` /
 * `canReplyAsDev` / `canViewInternal` 渲染。
 */

import { http, request, toQuery } from './http'
import type { PageResult } from './types'

export type FeedbackCategory = 'bug' | 'suggestion' | 'feature' | 'other'
export type FeedbackSeverity = 'p0' | 'p1' | 'p2' | 'p3'
export type FeedbackStatus = 'open' | 'in_progress' | 'resolved' | 'closed' | 'rejected' | 'duplicate'
export type FeedbackScope = 'all' | 'mine' | 'assigned' | 'unread' | 'voted'
export type FeedbackReplyKind =
  | 'comment'
  | 'fix'
  | 'plan'
  | 'release'
  | 'needmore'
  | 'wontfix'
  | 'duplicate'
  | 'internal'
  | 'verify'
  | 'reopen'

export interface FeedbackAttachment {
  id: number
  name: string
  /** 相对路径 `/api/v1/feedback/attachments/{id}` —— **必须带 Authorization 头取**，不能直连 `<img src>` */
  url: string
  size: number
  contentType: string
  feedbackId: number | null
  replyId: number | null
}

export interface FeedbackItem {
  id: number
  caseNo: string
  category: FeedbackCategory
  categoryText: string
  title: string
  content: string
  status: FeedbackStatus
  statusText: string
  severity: FeedbackSeverity | ''
  moduleName: string
  pagePath: string
  pageUrl: string
  userAgent: string
  clientIp: string
  appVersion: string
  reporterId: number
  reporterName: string
  reporterDept: string
  assigneeId: number | null
  assigneeName: string
  duplicateOf: string
  resolution: string
  tags: string
  isPublic: boolean
  voteCount: number
  replyCount: number
  viewCount: number
  firstReadAt: string
  firstReplyAt: string
  resolvedAt: string
  resolvedByName: string
  closedAt: string
  lastActivityAt: string
  voted: boolean
  read: boolean
  createTime: string
  updateTime: string
}

export interface FeedbackReply {
  id: number
  feedbackId: number
  kind: FeedbackReplyKind
  content: string
  authorId: number
  authorName: string
  isDeveloper: boolean
  isInternal: boolean
  statusFrom: string
  statusTo: string
  attachments: FeedbackAttachment[]
  createTime: string
}

export interface FeedbackDetail extends FeedbackItem {
  attachments: FeedbackAttachment[]
  replies: FeedbackReply[]
  canTriage: boolean
  canReplyAsDev: boolean
  canViewInternal: boolean
  /** 提交人确认已解决（resolved -> closed） */
  canConfirm?: boolean
  /** 提交人复议重开（resolved/closed -> open） */
  canReopen?: boolean
}

/** `GET /feedback/feedbacks/counts`：`all` + 6 个状态 + 4 个视图计数 */
export interface FeedbackCounts extends Record<string, number> {
  all: number
  open: number
  in_progress: number
  resolved: number
  closed: number
  rejected: number
  duplicate: number
  mine: number
  assigned: number
  voted: number
  unread: number
}

export interface FeedbackPolicy {
  maxMb: number
  extensions: string[]
  accept: string
}

export interface FeedbackCreatePayload {
  category: FeedbackCategory
  title: string
  content: string
  moduleName?: string
  pagePath?: string
  pageUrl?: string
  userAgent?: string
  isPublic?: boolean
  attachmentIds?: number[]
}

export interface FeedbackTriagePayload {
  severity?: FeedbackSeverity | ''
  status?: FeedbackStatus | ''
  assigneeId?: number | null
  duplicateOf?: string
  tags?: string
  comment?: string
}

export interface FeedbackReplyPayload {
  kind: FeedbackReplyKind
  content: string
  attachmentIds?: number[]
  /** 空串 = 按回复类型自动流转；`'none'` = 只回复不流转 */
  nextStatus?: string
}

/* ---------------- 截图 ---------------- */

export function getFeedbackPolicy() {
  return request<FeedbackPolicy>({ url: '/feedback/attachment-policy', method: 'get' })
}

export function uploadFeedbackScreenshot(file: File) {
  const data = new FormData()
  data.append('file', file)
  return request<FeedbackAttachment>({ url: '/feedback/attachments', method: 'post', data })
}

export function deleteFeedbackScreenshot(id: number) {
  return request<{ id: number }>({ url: `/feedback/attachments/${id}`, method: 'delete' })
}

/**
 * 取截图二进制（预览 / 灯箱用）。
 *
 * 截图下载走**归属鉴权**（提交人 + 开发者），所以**不能**用 `<img src>` 直连 ——
 * 那样不带 `Authorization` 头。也不能走 `request<T>`：`responseType: 'blob'` 时
 * 响应拦截器原样返回 axios response（不拆信封），`request<T>` 取 `resp.data.data`
 * 会恒为 `undefined`。
 */
export async function getFeedbackScreenshotBlob(id: number): Promise<Blob> {
  const resp = await http.request<Blob>({
    url: `/feedback/attachments/${id}`,
    method: 'get',
    responseType: 'blob',
  })
  return resp.data as Blob
}

/* ---------------- 反馈单 ---------------- */

export function getFeedbackCounts(scope: FeedbackScope = 'all') {
  return request<FeedbackCounts>({ url: '/feedback/feedbacks/counts', method: 'get', params: { scope } })
}

export function listFeedbacks(
  params: {
    scope?: FeedbackScope
    page?: number
    size?: number
    q?: string
    filters?: Record<string, unknown>
    range?: Record<string, unknown>
    sort?: string
  } = {},
) {
  return request<PageResult<FeedbackItem>>({
    url: '/feedback/feedbacks',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function getFeedback(id: number) {
  return request<FeedbackDetail>({ url: `/feedback/feedbacks/${id}`, method: 'get' })
}

export function createFeedback(data: FeedbackCreatePayload) {
  return request<FeedbackItem>({ url: '/feedback/feedbacks', method: 'post', data })
}

export function updateFeedback(
  id: number,
  data: Partial<FeedbackCreatePayload> & { attachmentIds?: number[] },
) {
  return request<FeedbackItem>({ url: `/feedback/feedbacks/${id}`, method: 'put', data })
}

export function deleteFeedback(id: number) {
  return request<{ id: number }>({ url: `/feedback/feedbacks/${id}`, method: 'delete' })
}

/** 「我也遇到」—— 同一单据再点一次即取消 */
export function toggleFeedbackVote(id: number) {
  return request<{ id: number; voted: boolean; voteCount: number }>({
    url: `/feedback/feedbacks/${id}/vote`,
    method: 'post',
  })
}

/** 开发者已读回执（打开详情页时后端已自动写，这里供列表页「标记已读」用） */
export function markFeedbackRead(id: number) {
  return request<{ id: number; read: boolean; firstReadAt: string }>({
    url: `/feedback/feedbacks/${id}/read`,
    method: 'post',
  })
}

export function triageFeedback(id: number, data: FeedbackTriagePayload) {
  return request<{ id: number; changes: Record<string, unknown>; feedback: FeedbackItem }>({
    url: `/feedback/feedbacks/${id}/triage`,
    method: 'post',
    data,
  })
}

export function replyFeedback(id: number, data: FeedbackReplyPayload) {
  return request<{ reply: FeedbackReply; feedback: FeedbackItem }>({
    url: `/feedback/feedbacks/${id}/replies`,
    method: 'post',
    data,
  })
}

/** 提交人确认已解决（resolved → closed） */
export function confirmFeedback(id: number, content = '') {
  return request<{ reply: FeedbackReply; feedback: FeedbackItem }>({
    url: `/feedback/feedbacks/${id}/confirm`,
    method: 'post',
    data: { content },
  })
}

/** 提交人复议重开（resolved/closed → open） */
export function reopenFeedback(id: number, content: string) {
  return request<{ reply: FeedbackReply; feedback: FeedbackItem }>({
    url: `/feedback/feedbacks/${id}/reopen`,
    method: 'post',
    data: { content },
  })
}

export function deleteFeedbackReply(replyId: number) {
  return request<{ id: number }>({ url: `/feedback/replies/${replyId}`, method: 'delete' })
}
