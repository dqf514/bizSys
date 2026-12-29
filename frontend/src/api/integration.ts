import { request, toQuery } from './http'
import type { IntgJob, IntgLink, PageResult } from './types'

/* ---------------- 集成适配（`/integration`） ----------------
 *
 * 本域**不是**九件套台账（没有 `/meta` / `/transitions` / `/export`）：
 * 连接配置是「配置」、执行任务是「对外推送留痕」，都只需要列表 + 计数 + 详情 + 几个动作。
 */

/** 连接方向 / 连接状态 / 任务执行态的合法取值（英文码，中文标签在前端 i18n） */
export const INTG_DIRECTIONS = ['inbound', 'outbound', 'bidirectional'] as const
export const INTG_LINK_STATUSES = ['active', 'disabled'] as const
export const INTG_JOB_STATUSES = ['queued', 'running', 'done', 'failed'] as const

/* ---------------- 连接配置 ---------------- */

export function listLinks(params: Record<string, unknown> = {}): Promise<PageResult<IntgLink>> {
  return request<PageResult<IntgLink>>({
    url: '/integration/links',
    method: 'get',
    params: toQuery(params),
  })
}

/** 状态页签计数（`all` 永远在最左） */
export function linkCounts(): Promise<Record<string, number>> {
  return request<Record<string, number>>({ url: '/integration/links/counts', method: 'get' })
}

export function getLink(id: number): Promise<IntgLink> {
  return request<IntgLink>({ url: `/integration/links/${id}`, method: 'get' })
}

export function createLink(payload: Record<string, unknown>): Promise<IntgLink> {
  return request<IntgLink>({ url: '/integration/links', method: 'post', data: payload })
}

/**
 * 编辑连接配置。
 *
 * **必须原样回传 `linkKey`**（它是任务表里的软引用键，后端拒绝修改），
 * 并带上详情里的 `version` 做乐观锁 —— 两个人同时改连接配置时版本对不上会被拒。
 */
export function updateLink(id: number, payload: Record<string, unknown>): Promise<IntgLink> {
  return request<IntgLink>({ url: `/integration/links/${id}`, method: 'put', data: payload })
}

/** 软删进回收站（历史任务不级联删除，仍指向该 `linkKey`） */
export function deleteLink(id: number): Promise<{ id: number; deleted: boolean }> {
  return request<{ id: number; deleted: boolean }>({
    url: `/integration/links/${id}`,
    method: 'delete',
  })
}

/* ---------------- 执行任务 ---------------- */

export function listJobs(params: Record<string, unknown> = {}): Promise<PageResult<IntgJob>> {
  return request<PageResult<IntgJob>>({
    url: '/integration/jobs',
    method: 'get',
    params: toQuery(params),
  })
}

export function jobCounts(): Promise<Record<string, number>> {
  return request<Record<string, number>>({ url: '/integration/jobs/counts', method: 'get' })
}

export function getJob(id: number): Promise<IntgJob> {
  return request<IntgJob>({ url: `/integration/jobs/${id}`, method: 'get' })
}

/**
 * 登记一次推送任务（恒为 `queued`）。
 *
 * **不立即执行** —— 执行只发生在重试端点里；`status` / `attempt` 不接受入参。
 */
export function createJob(payload: Record<string, unknown>): Promise<IntgJob> {
  return request<IntgJob>({ url: '/integration/jobs', method: 'post', data: payload })
}

/**
 * 立即同步重试一次推送（仅 `failed` / `queued` 且未超最大尝试次数）。
 *
 * 走真实企微/SMTP 通道；未配凭据/未启用/外部失败时会抛错，但失败状态与原因已落库留痕。
 */
export function retryJob(id: number): Promise<IntgJob> {
  return request<IntgJob>({ url: `/integration/jobs/${id}/retry`, method: 'post' })
}

/** 桩执行：显式标成 `done`，结果里永远带 `{"stub": true}`（假成功可查） */
export function stubJob(id: number): Promise<IntgJob> {
  return request<IntgJob>({ url: `/integration/jobs/${id}/stub`, method: 'post' })
}

/** 受控测试发送（验证连接真实可用性；结果写入连接的最近测试时间与结果） */
export function testLink(id: number, payload: { toEmail?: string; userId?: number }) {
  return request<{ ok: boolean; message: string; lastTestAt: string }>({
    url: `/integration/links/${id}/test`,
    method: 'post',
    data: payload,
  })
}
