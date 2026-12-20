/** 访客与安全域（B3）接口客户端：区域 / 访客单 / 凭证 / 审计日志 / NDA / 黑名单 / 交接 / 预警。 */
import { download, request, toQuery } from './http'
import type {
  ListQuery,
  NdaVerifyResult,
  PageResult,
  VisitorAccessLog,
  VisitorAccessLogSummary,
  VisitorAlert,
  VisitorBlacklist,
  VisitorCredential,
  VisitorHandover,
  VisitorNda,
  VisitorStats,
  VisitorVisit,
  VisitorVisitInput,
  VisitorZone,
  VisitorZoneInput,
  VisitorInviteLink,
  GuardBoard,
  VipPass,
  VipPassInput,
  FreightRecord,
} from './types'

/* ---------------- 区域 ---------------- */

export function listVisitorZones(params: ListQuery) {
  return request<PageResult<VisitorZone>>({
    url: '/visitor/zones',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function visitorZoneCounts() {
  return request<Record<string, number>>({ url: '/visitor/zones/counts', method: 'get' })
}

export function createVisitorZone(data: VisitorZoneInput) {
  return request<VisitorZone>({ url: '/visitor/zones', method: 'post', data })
}

export function updateVisitorZone(id: number, data: VisitorZoneInput) {
  return request<VisitorZone>({ url: `/visitor/zones/${id}`, method: 'put', data })
}

export function toggleVisitorZone(id: number, status: 'enabled' | 'disabled') {
  return request<VisitorZone>({
    url: `/visitor/zones/${id}/toggle`,
    method: 'post',
    params: { status },
  })
}

/* ---------------- 访客登记 ---------------- */

export function listVisitorVisits(params: ListQuery) {
  return request<PageResult<VisitorVisit>>({
    url: '/visitor/visits',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function visitorVisitCounts() {
  return request<Record<string, number>>({ url: '/visitor/visits/counts', method: 'get' })
}

export function visitorStats() {
  return request<VisitorStats>({ url: '/visitor/visits/stats', method: 'get' })
}

export function getVisitorVisit(id: number) {
  return request<VisitorVisit>({ url: `/visitor/visits/${id}`, method: 'get' })
}

export function createVisitorVisit(data: VisitorVisitInput) {
  return request<VisitorVisit>({ url: '/visitor/visits', method: 'post', data })
}

/**
 * 内网访客单提交审批（走通用审批引擎 `biz_type=visitor_visit`）。
 *
 * **无请求体** —— `hostUserId` / `hostDeptId` / `securityLevel` / `zoneIds` 等流程变量
 * 全部由后端从单据行推导（`FORM_USER` / `FORM_ROLE` / `FORM_DEPT_LEADER` 节点按这些变量
 * 解析审批人），前端不需要也不应该重复传。
 *
 * 流程总开关关闭时后端抛 70006；未配置启用的流程定义时按 `passThrough` 直通为 `approved`。
 */
export function submitVisitorVisit(id: number) {
  return request<VisitorVisit>({ url: `/visitor/visits/${id}/submit`, method: 'post' })
}

export function approveVisitorVisit(
  id: number,
  data: { level?: string; action: 'approve' | 'reject'; comment?: string },
) {
  return request<VisitorVisit>({ url: `/visitor/visits/${id}/approve`, method: 'post', data })
}

export function checkInVisitorVisit(
  id: number,
  data: { method?: string; device_id?: string; credential_no?: string },
) {
  return request<VisitorVisit>({ url: `/visitor/visits/${id}/checkin`, method: 'post', data })
}

export function checkOutVisitorVisit(id: number, data: { method?: string; device_id?: string }) {
  return request<VisitorVisit>({ url: `/visitor/visits/${id}/checkout`, method: 'post', data })
}

/** 门岗手续（0.85.0）：证件 / 手机寄存与访客卡发放回收；只提交本次真正要办的项 */
export function frontdeskVisitorVisit(
  id: number,
  data: { idDeposit?: boolean | null; phoneDeposit?: boolean | null; cardNo?: string; cardReturn?: boolean },
) {
  return request<VisitorVisit>({ url: `/visitor/visits/${id}/frontdesk`, method: 'post', data })
}

/** 门岗扫码签到（0.85.0）：二维码内容（短链或裸凭证码）→ 解析 → 签到 */
export function scanCheckinGuard(payload: string) {
  return request<VisitorVisit>({ url: '/visitor/guard/scan-checkin', method: 'post', data: { payload } })
}

/* ---------------- VIP 通行卡（0.86.0） ---------------- */

export function listVipPasses(params: ListQuery) {
  return request<{ items: VipPass[]; total: number; page: number; size: number }>({
    url: '/visitor/vip-passes',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function vipPassCounts() {
  return request<Record<string, number>>({ url: '/visitor/vip-passes/counts', method: 'get' })
}

export function createVipPass(data: VipPassInput) {
  return request<VipPass>({ url: '/visitor/vip-passes', method: 'post', data })
}

export function updateVipPass(id: number, data: VipPassInput) {
  return request<VipPass>({ url: `/visitor/vip-passes/${id}`, method: 'put', data })
}

export function toggleVipPass(id: number, status: 'active' | 'suspended' | 'revoked') {
  return request<VipPass>({ url: `/visitor/vip-passes/${id}/toggle`, method: 'post', params: { status } })
}

export function deleteVipPass(id: number) {
  return request<{ id: number }>({ url: `/visitor/vip-passes/${id}`, method: 'delete' })
}

/** 门岗核验 VIP 卡（卡号或编号）；不抛错，返回 pass/reason */
export function verifyVipPass(identifier: string, deviceId = '') {
  return request<{ pass: boolean; reason: string; passNo?: string; holderName?: string; plateNo?: string; zoneNames?: string; validTo?: string }>({
    url: '/visitor/vip-passes/verify',
    method: 'post',
    data: { identifier, device_id: deviceId },
  })
}

/* ---------------- 货运车辆登记（0.87.0） ---------------- */

export function listFreights(params: ListQuery) {
  return request<{ items: FreightRecord[]; total: number; page: number; size: number }>({
    url: '/visitor/freights',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function freightCounts() {
  return request<Record<string, number>>({ url: '/visitor/freights/counts', method: 'get' })
}

export function createFreight(data: Record<string, unknown>) {
  return request<FreightRecord>({ url: '/visitor/freights', method: 'post', data })
}

/** 门岗留存：司机证件（三选一）与手机；传了才动 */
export function depositFreight(
  id: number,
  data: { docType?: string; docNo?: string; docDeposited?: boolean | null; phoneDeposited?: boolean | null },
) {
  return request<FreightRecord>({ url: `/visitor/freights/${id}/deposit`, method: 'post', data })
}

export function escortFreight(id: number) {
  return request<FreightRecord>({ url: `/visitor/freights/${id}/escort`, method: 'post' })
}

export function leaveFreight(id: number) {
  return request<FreightRecord>({ url: `/visitor/freights/${id}/leave`, method: 'post' })
}

export function cancelFreight(id: number, remark = '') {
  return request<FreightRecord>({ url: `/visitor/freights/${id}/cancel`, method: 'post', data: { remark } })
}

export function deleteFreight(id: number) {
  return request<{ id: number }>({ url: `/visitor/freights/${id}`, method: 'delete' })
}

export function cancelVisitorVisit(id: number) {
  return request<VisitorVisit>({ url: `/visitor/visits/${id}/cancel`, method: 'post' })
}

export function exportVisitorVisits(params: ListQuery) {
  return download(
    {
      url: '/visitor/visits/export',
      method: 'post',
      data: toQuery(params as Record<string, unknown>),
    },
    'visitor-visits.xlsx',
  )
}

/* ---------------- 通行凭证 ---------------- */

export function listVisitorCredentials(params: ListQuery) {
  return request<PageResult<VisitorCredential>>({
    url: '/visitor/credentials',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function verifyVisitorCredential(data: {
  credential_no: string
  zone_id?: number | null
  method?: string
  device_id?: string
  direction?: string
}) {
  return request<{ pass: boolean; reason: string; credentialNo: string; visitId: number | null }>({
    url: '/visitor/credentials/verify',
    method: 'post',
    data,
  })
}

export function revokeVisitorCredential(id: number) {
  return request<{ id: number; status: string }>({
    url: `/visitor/credentials/${id}/revoke`,
    method: 'post',
  })
}

/* ---------------- 合规审计（只读） ---------------- */

export function listVisitorAccessLogs(params: ListQuery) {
  return request<PageResult<VisitorAccessLog>>({
    url: '/visitor/access-logs',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function visitorAccessLogSummary(days = 7) {
  return request<VisitorAccessLogSummary>({
    url: '/visitor/access-logs/summary',
    method: 'get',
    params: { days },
  })
}

export function exportVisitorAccessLogs(params: ListQuery) {
  return download(
    {
      url: '/visitor/access-logs/export',
      method: 'post',
      data: toQuery(params as Record<string, unknown>),
    },
    'visitor-access-logs.xlsx',
  )
}

/* ---------------- 预警 ---------------- */

export function listVisitorAlerts(params: ListQuery) {
  return request<PageResult<VisitorAlert>>({
    url: '/visitor/alerts',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function visitorAlertCounts() {
  return request<Record<string, number>>({ url: '/visitor/alerts/counts', method: 'get' })
}

export function scanVisitorOverdue() {
  return request<{ scanned: number }>({ url: '/visitor/alerts/scan', method: 'post' })
}

export function handleVisitorAlert(id: number, data: { status: 'handled' | 'ignored'; handle_remark?: string }) {
  return request<{ id: number; status: string }>({
    url: `/visitor/alerts/${id}/handle`,
    method: 'post',
    data,
  })
}

/* ---------------- NDA ---------------- */

export function listVisitorNdas(params: ListQuery) {
  return request<PageResult<VisitorNda>>({
    url: '/visitor/nda',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function visitorNdaCounts() {
  return request<Record<string, number>>({ url: '/visitor/nda/counts', method: 'get' })
}

export function signVisitorNda(data: {
  title?: string
  template?: string
  visitor_name: string
  visitor_company?: string
  signer_title?: string
  id_no?: string
  signature_data?: string
  visit_id?: number | null
  valid_from?: string | null
  valid_to?: string | null
  remark?: string
}) {
  return request<VisitorNda>({ url: '/visitor/nda', method: 'post', data })
}

export function revokeVisitorNda(id: number) {
  return request<VisitorNda>({ url: `/visitor/nda/${id}/revoke`, method: 'post' })
}

/* ---------------- 黑名单 ---------------- */

export function listVisitorBlacklist(params: ListQuery) {
  return request<PageResult<VisitorBlacklist>>({
    url: '/visitor/blacklist',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function visitorBlacklistCounts() {
  return request<Record<string, number>>({ url: '/visitor/blacklist/counts', method: 'get' })
}

export function createVisitorBlacklist(data: Partial<VisitorBlacklist>) {
  return request<VisitorBlacklist>({ url: '/visitor/blacklist', method: 'post', data })
}

export function updateVisitorBlacklist(id: number, data: Partial<VisitorBlacklist>) {
  return request<VisitorBlacklist>({ url: `/visitor/blacklist/${id}`, method: 'put', data })
}

export function toggleVisitorBlacklist(id: number, status: 'enabled' | 'disabled') {
  return request<VisitorBlacklist>({
    url: `/visitor/blacklist/${id}/toggle`,
    method: 'post',
    params: { status },
  })
}

/* ---------------- 样品 / 样车交接 ---------------- */

export function listVisitorHandovers(params: ListQuery) {
  return request<PageResult<VisitorHandover>>({
    url: '/visitor/handovers',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function createVisitorHandover(data: {
  visit_id?: number | null
  sample_no: string
  sample_name?: string
  barcode?: string
  sample_type?: string
  qty?: number
  handover_user_name?: string
  receive_user_name?: string
  remark?: string
}) {
  return request<VisitorHandover>({ url: '/visitor/handovers', method: 'post', data })
}

/* ---------------- NDA 验签（B9 合规 2.4） ---------------- */

/** 验签结论：valid 有效 / invalid 签名与内容不一致 / legacy-unverifiable 存量行（无密钥绑定） */
export function verifyVisitorNda(id: number) {
  return request<NdaVerifyResult>({ url: `/visitor/nda/${id}/verify`, method: 'get' })
}

/* ---------------- 邀请链接 / 门岗看板（0.44.0） ---------------- */

/** 生成**本人**的访客邀请链接（发微信给来访者，被访人预填并锁定；7 天自然过期） */
export function createVisitorInvite() {
  return request<VisitorInviteLink>({ url: '/visitor/invites', method: 'post' })
}

/** 门岗看板：今天 / 明天 / 全部的预约（大字 + 直接签到签离） */
export function getGuardBoard(params: { scope?: string; date?: string; status?: string } = {}) {
  return request<GuardBoard>({ url: '/visitor/guard/board', method: 'get', params })
}
