import { request, download, toQuery } from './http'
import type {
  AdminUser,
  AuditAnchorEntry,
  AuditChainVerifyResult,
  AuditEvidenceDetail,
  AuditFailureRow,
  AuditLog,
  ChangelogPayload,
  Dept,
  DictItem,
  DictItemOption,
  DictType,
  FlowDef,
  FlowDefSaveResult,
  FlowPackageImportResult,
  ListQuery,
  LoginLog,
  MenuNode,
  NavPreset,
  NumberRule,
  PageResult,
  RecycleEntry,
  Role,
} from './types'

// ---- users ----
export interface UserOption {
  id: number
  label: string
  sub?: string
  deptName?: string
}

export interface UserOptionsQuery {
  /** 限定角色 code（逗号分隔，任一匹配） */
  role?: string
  /** 限定部门 id（用户主部门） */
  deptId?: number | null
  /** 按 id 批量解析已选值（含已停用账号） */
  ids?: number[]
  limit?: number
}

export function userOptions(q?: string, opts: UserOptionsQuery = {}) {
  const params: Record<string, unknown> = {}
  if (q) params.q = q
  if (opts.role) params.role = opts.role
  if (opts.deptId != null) params.dept_id = opts.deptId
  if (opts.ids?.length) params.ids = opts.ids.join(',')
  if (opts.limit) params.limit = opts.limit
  return request<UserOption[]>({
    url: '/admin/users/options',
    method: 'get',
    params,
  })
}

export function listUsers(params: ListQuery) {
  return request<PageResult<AdminUser>>({
    url: '/admin/users',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function userCounts() {
  return request<Record<string, number>>({ url: '/admin/users/counts', method: 'get' })
}

export function createUser(data: Partial<AdminUser> & { password?: string }) {
  return request<AdminUser>({ url: '/admin/users', method: 'post', data })
}

export function updateUser(id: number, data: Partial<AdminUser>) {
  return request<AdminUser>({ url: `/admin/users/${id}`, method: 'put', data })
}

export function deleteUser(id: number) {
  return request<void>({ url: `/admin/users/${id}`, method: 'delete' })
}

export function resetUserPassword(id: number, password: string) {
  return request<void>({
    url: `/admin/users/${id}/reset-password`,
    method: 'post',
    data: { password },
  })
}

export function exportUsers(params: ListQuery) {
  return download(
    {
      url: '/admin/users/export',
      method: 'post',
      data: toQuery(params as Record<string, unknown>),
    },
    'users.xlsx',
  )
}

// ---- roles ----
export function listRoles(params: ListQuery = {}) {
  return request<PageResult<Role>>({
    url: '/admin/roles',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function createRole(data: Partial<Role>) {
  return request<Role>({ url: '/admin/roles', method: 'post', data })
}

export function updateRole(id: number, data: Partial<Role>) {
  return request<Role>({ url: `/admin/roles/${id}`, method: 'put', data })
}

export function deleteRole(id: number) {
  return request<void>({ url: `/admin/roles/${id}`, method: 'delete' })
}

export function grantRoleMenus(id: number, menuIds: number[]) {
  return request<void>({ url: `/admin/roles/${id}/menus`, method: 'put', data: { menuIds } })
}

/** 0.41.0 角色导航预设（落 sys_config，刻意不并进 RoleIn —— PUT 角色是全量覆盖） */
export function getRoleNavPreset(id: number) {
  return request<NavPreset>({ url: `/admin/roles/${id}/nav-preset`, method: 'get' })
}

export function saveRoleNavPreset(id: number, data: NavPreset) {
  return request<NavPreset>({ url: `/admin/roles/${id}/nav-preset`, method: 'put', data })
}

// ---- menus ----
export function menuTree(includeButtons = false) {
  return request<MenuNode[]>({
    url: '/admin/menus/tree',
    method: 'get',
    params: includeButtons ? { include_buttons: '1' } : {},
  })
}

export function createMenu(data: Partial<MenuNode>) {
  return request<MenuNode>({ url: '/admin/menus', method: 'post', data })
}

export function updateMenu(id: number, data: Partial<MenuNode>) {
  return request<MenuNode>({ url: `/admin/menus/${id}`, method: 'put', data })
}

export function deleteMenu(id: number) {
  return request<void>({ url: `/admin/menus/${id}`, method: 'delete' })
}

// ---- dict ----
export function dictTypes() {
  return request<DictType[]>({ url: '/admin/dict/types', method: 'get' })
}

export function exportDicts() {
  return download({ url: '/admin/dict/types/export', method: 'get' }, 'dicts.xlsx')
}

export function dictItems(type: string) {
  return request<DictItemOption[]>({
    url: '/admin/dict/items',
    method: 'get',
    params: { type },
  })
}

export function createDictType(data: Partial<DictType>) {
  return request<DictType>({ url: '/admin/dict/types', method: 'post', data })
}

export function createDictItem(data: Partial<DictItem> & { dictTypeCode: string }) {
  return request<DictItem>({ url: '/admin/dict/items', method: 'post', data })
}

export function updateDictItem(id: number, data: Partial<DictItem>) {
  return request<DictItem>({ url: `/admin/dict/items/${id}`, method: 'put', data })
}

export function deleteDictItem(id: number) {
  return request<void>({ url: `/admin/dict/items/${id}`, method: 'delete' })
}

// ---- number rules ----
export function listNumberRules() {
  return request<NumberRule[] | PageResult<NumberRule>>({
    url: '/admin/number-rules',
    method: 'get',
  })
}

export function createNumberRule(data: Partial<NumberRule>) {
  return request<NumberRule>({ url: '/admin/number-rules', method: 'post', data })
}

export function updateNumberRule(id: number, data: Partial<NumberRule>) {
  return request<NumberRule>({ url: `/admin/number-rules/${id}`, method: 'put', data })
}

export function previewNumberRule(data: Partial<NumberRule>) {
  return request<{ preview: string }>({ url: '/admin/number-rules/preview', method: 'post', data })
}

export function resetNumberRule(id: number, value: number) {
  return request<{ period: string; value: number }>({
    url: `/admin/number-rules/${id}/reset`,
    method: 'post',
    data: { value },
  })
}

// ---- audit logs ----
export function listAuditLogs(params: ListQuery) {
  return request<PageResult<AuditLog>>({
    url: '/admin/audit-logs',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function exportAuditLogs(params: ListQuery) {
  return download(
    { url: '/admin/audit-logs/export', method: 'get', params: toQuery(params as Record<string, unknown>) },
    'audit_logs.xlsx',
  )
}

/** 登录日志（含 IP 属地） */
export function listLoginLogs(params: ListQuery) {
  return request<PageResult<LoginLog>>({
    url: '/admin/login-logs',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

/**
 * 审计写入失败台账（`sys_audit_failure`）—— 证据缺口可见化。
 *
 * 注意：该端点**不走** `apply_list_filters`，`module` / `action` 是**普通查询参数**
 * （不是 `filters[]`），`start` / `end` 是 ISO 日期时间（不是 `range[]`）。
 */
export function listAuditFailures(params: {
  page?: number
  size?: number
  module?: string
  action?: string
  start?: string
  end?: string
}) {
  return request<PageResult<AuditFailureRow>>({
    url: '/admin/audit-failures',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

/* ---- 审计证据链（B9） ---- */

/** 链完整性校验：断链 / 篡改 / 截断 / 链头被改 */
export function verifyAuditChain(params?: { mode?: 'full' | 'since_anchor'; fromSeq?: number }) {
  return request<AuditChainVerifyResult>({
    url: '/admin/audit-logs/chain/verify',
    method: 'get',
    params: params ?? {},
  })
}

/** 立即锚定当前链头（锚点写在 DB 之外的文件） */
export function createAuditAnchor() {
  return request<AuditAnchorEntry>({ url: '/admin/audit-logs/anchor', method: 'post' })
}

/** 锚点历史 */
export function listAuditAnchors() {
  return request<{ items: AuditAnchorEntry[] }>({ url: '/admin/audit-logs/anchors', method: 'get' })
}

/** 单条审计证据详情（含重算哈希比对） */
export function getAuditEvidence(id: number) {
  return request<AuditEvidenceDetail>({ url: `/admin/audit-logs/${id}/evidence`, method: 'get' })
}

// ---- depts ----
export function listDepts() {
  return request<Dept[] | PageResult<Dept>>({ url: '/admin/depts', method: 'get' })
}

export function exportDepts() {
  return download({ url: '/admin/depts/export', method: 'get' }, 'depts.xlsx')
}

export function createDept(data: Partial<Dept>) {
  return request<Dept>({ url: '/admin/depts', method: 'post', data })
}

export function updateDept(id: number, data: Partial<Dept>) {
  return request<Dept>({ url: `/admin/depts/${id}`, method: 'put', data })
}

/** 部门任职成员（负责人 isLeader / 主部门 isPrimary），供部门管理与组织审批解析 */
export interface DeptMember {
  userId: number
  username: string
  userName: string
  userStatus: string
  isPrimary: number
  isLeader: number
}

export function listDeptMembers(id: number) {
  return request<DeptMember[]>({ url: `/admin/depts/${id}/members`, method: 'get' })
}

export function setDeptMembers(id: number, members: { userId: number; isPrimary: number; isLeader: number }[]) {
  return request<void>({ url: `/admin/depts/${id}/members`, method: 'put', data: { members } })
}

// ---- flow definitions ----
export function listFlowDefs() {
  return request<FlowDef[] | PageResult<FlowDef>>({ url: '/approval/definitions', method: 'get' })
}

export function createFlowDef(data: Partial<FlowDef>) {
  return request<FlowDefSaveResult>({ url: '/approval/definitions', method: 'post', data })
}

export function updateFlowDef(id: number, data: Partial<FlowDef>) {
  return request<FlowDefSaveResult>({ url: `/approval/definitions/${id}`, method: 'put', data })
}

export function deleteFlowDef(id: number) {
  return request<{ disabled?: boolean }>({ url: `/approval/definitions/${id}`, method: 'delete' })
}

// ---- 流程包（E1：审批流程 JSON 化，批量导入导出）----
export const FLOW_PACKAGE_SCHEMA = 'bizsys.flowpackage/v1'

/** 导出单个流程包（JSON 文件） */
export function exportFlowPackage(code: string) {
  return download(
    { url: `/approval/definitions/${encodeURIComponent(code)}/package`, method: 'get' },
    `${code}.json`,
  )
}

/** 导出全部流程包（JSON 文件，可按 bizType 过滤） */
export function exportAllFlowPackages(bizType = '') {
  return download(
    { url: '/approval/packages/export-all', method: 'get', params: bizType ? { bizType } : {} },
    'flow_packages.json',
  )
}

/** 导入流程包（幂等 upsert 表单 + 流程定义） */
export function importFlowPackages(payload: unknown, dryRun = false) {
  return request<FlowPackageImportResult>({
    url: '/approval/packages/import',
    method: 'post',
    params: { dryRun },
    data: payload,
  })
}

/** 导出 OA 表单对应的流程包（JSON 文件） */
export function exportOaFormPackage(formId: number) {
  return download({ url: `/oa/admin/forms/${formId}/package`, method: 'get' }, `form_${formId}.json`)
}

// ---- 变更日志（Keep a Changelog）----
export function getChangelog() {
  return request<ChangelogPayload>({ url: '/admin/changelog', method: 'get' })
}

// ---- 全站回收站（B11）----
export function listRecycleBin(params: ListQuery) {
  return request<PageResult<RecycleEntry>>({
    url: '/admin/recycle',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function recycleModules() {
  return request<{ items: { module: string; count: number }[] }>({
    url: '/admin/recycle/modules',
    method: 'get',
  })
}

export function getRecycleSettings() {
  return request<{ retentionDays: number; options?: number[] }>({ url: '/admin/recycle/settings', method: 'get' })
}

export function updateRecycleSettings(retentionDays: number) {
  return request<{ retentionDays: number }>({
    url: '/admin/recycle/settings',
    method: 'put',
    data: { retentionDays },
  })
}

export function restoreRecycleEntry(id: number) {
  return request<{ id: number }>({ url: `/admin/recycle/${id}/restore`, method: 'post' })
}

export function purgeRecycleEntry(id: number) {
  return request<{ id: number }>({ url: `/admin/recycle/${id}/purge`, method: 'post' })
}

// ---- API Key 管理（0.54.0）----
export interface ApiKeyItem {
  id: number
  name: string
  keyPrefix: string
  ownerId: number
  ownerName: string
  permissions: string[]
  rateLimitPerMinute: number
  rateLimitPerDay: number
  status: 'enabled' | 'disabled'
  expired: boolean
  expiresAt: string
  lastUsedAt: string
  lastUsedIp: string
  remark: string
  createdByName: string
  createTime: string
  updateTime: string
}

export interface ApiKeyLogItem {
  id: number
  apiKeyId: number
  apiKeyName: string
  method: string
  path: string
  statusCode: number
  durationMs: number
  clientIp: string
  userAgent: string
  traceId: string
  createTime: string
}

export interface ApiKeyPermissionOption {
  code: string
  label: string
}

export interface ApiKeyPayload {
  name: string
  ownerId?: number | null
  permissions: string[]
  rateLimitPerMinute: number
  rateLimitPerDay: number
  expiresAt?: string | null
  remark?: string
}

export function listApiKeys(params: ListQuery) {
  return request<PageResult<ApiKeyItem>>({
    url: '/admin/api-keys',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function apiKeyCounts() {
  return request<{ all: number; enabled: number; disabled: number }>({
    url: '/admin/api-keys/counts',
    method: 'get',
  })
}

export function apiKeyPermissions() {
  return request<{ items: ApiKeyPermissionOption[]; wildcardAllowed: boolean }>({
    url: '/admin/api-keys/permissions',
    method: 'get',
  })
}

export function createApiKey(data: ApiKeyPayload) {
  return request<{ item: ApiKeyItem; key: string }>({ url: '/admin/api-keys', method: 'post', data })
}

export function updateApiKey(id: number, data: Partial<ApiKeyPayload> & { status?: string }) {
  return request<ApiKeyItem>({ url: `/admin/api-keys/${id}`, method: 'put', data })
}

export function rotateApiKey(id: number) {
  return request<{ item: ApiKeyItem; key: string }>({
    url: `/admin/api-keys/${id}/rotate`,
    method: 'post',
  })
}

export function deleteApiKey(id: number) {
  return request<{ id: number }>({ url: `/admin/api-keys/${id}`, method: 'delete' })
}

export function listApiKeyLogs(id: number, params: ListQuery) {
  return request<PageResult<ApiKeyLogItem>>({
    url: `/admin/api-keys/${id}/logs`,
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}
