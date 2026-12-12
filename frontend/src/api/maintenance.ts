import { download, request } from './http'

export interface BackupSettings {
  enabled: boolean
  time: string
  retention: number
  dir: string
  mysqldumpAvailable: boolean
  dbBackend: string
}

export interface MaintenanceSettings {
  backup: BackupSettings
  showDemoAccounts: boolean
}

export interface BackupFile {
  name: string
  size: number
  kind: string
  tool: string
  createdAt: string
  filesName: string
  filesSize: number
}

export interface PurgeResult {
  counts: Record<string, number>
  backup: BackupFile
}

/** 备份校验的单项结果（sha256 重算 vs `.meta.json` 基线） */
export interface BackupVerifyCheck {
  target: string
  expected: string
  actual: string
  ok: boolean
  /** meta 缺该字段（旧备份）时的说明 */
  note?: string
}

/**
 * `GET /admin/maintenance/backups/{name}/verify` 的返回。
 *
 * meta 缺失 / 无 sha256（旧备份）时 `ok=false` 并给 `error` 说明原因 —— **不假装通过**。
 */
export interface BackupVerifyResult {
  ok: boolean
  checks: BackupVerifyCheck[]
  rowCounts?: Record<string, number>
  totalRows?: number | null
  createdAt?: string
  error?: string
}

export function getMaintenanceSettings() {
  return request<MaintenanceSettings>({ url: '/admin/maintenance/settings', method: 'get' })
}

export function updateMaintenanceSettings(data: {
  backup?: { enabled?: boolean; time?: string; retention?: number; dir?: string }
  showDemoAccounts?: boolean
}) {
  return request<MaintenanceSettings>({ url: '/admin/maintenance/settings', method: 'put', data })
}

export function runBackup() {
  return request<BackupFile>({ url: '/admin/maintenance/backup/run', method: 'post' })
}

export function listBackups() {
  return request<BackupFile[]>({ url: '/admin/maintenance/backups', method: 'get' })
}

/**
 * 全库转储下载。
 * 后端要求 `admin:backup:manage` + **step-up 二次验证** + 强制审计（审计写失败即拒绝下载），
 * 所以必须带上 `X-Step-Up-Token`。
 */
export function downloadBackup(name: string, stepUpToken: string) {
  return download(
    {
      url: `/admin/maintenance/backups/${encodeURIComponent(name)}/download`,
      method: 'get',
      headers: { 'X-Step-Up-Token': stepUpToken },
    },
    name,
  )
}

export function downloadBackupFiles(name: string, stepUpToken: string) {
  const fileName = name.replace(/\.sql\.gz$/, '.files.tar.gz')
  return download(
    {
      url: `/admin/maintenance/backups/${encodeURIComponent(name)}/files/download`,
      method: 'get',
      headers: { 'X-Step-Up-Token': stepUpToken },
    },
    fileName,
  )
}

export function deleteBackup(name: string) {
  return request<null>({ url: `/admin/maintenance/backups/${encodeURIComponent(name)}`, method: 'delete' })
}

/**
 * 重算备份产物的 sha256 并与 `.meta.json` 比对（恢复前 / 恢复后都该跑一次）。
 *
 * 后端 `maintenance/backup.py::verify_backup` 早已实现，但此前**从未挂成端点** ——
 * 管理员只能自己下载 `.meta.json` 手工算哈希。权限 `admin:backup:manage`，写强制审计。
 */
export function verifyBackup(name: string) {
  return request<BackupVerifyResult>({
    url: `/admin/maintenance/backups/${encodeURIComponent(name)}/verify`,
    method: 'get',
  })
}

/** B14：一键清空前的邮箱确认码发送结果 */
export interface PurgeCodeResult {
  sent: boolean
  cooldown: number
  mode: 'real' | 'debug'
  /** 掩码后的管理员邮箱 */
  target: string
  /** 仅非生产环境（ENV != prod）回显 */
  debugCode?: string
}

/** B14：给当前管理员登记的邮箱发 6 位确认码（60 秒冷却、5 分钟有效、一次性） */
export function sendPurgeCode() {
  return request<PurgeCodeResult>({ url: '/admin/maintenance/purge/send-code', method: 'post' })
}

export function purgeData(data: {
  password: string
  confirm: string
  /** 管理员邮箱收到的 6 位确认码（B14 第三道闸门） */
  emailCode: string
  forceBackupSkip?: boolean
}) {
  return request<PurgeResult>({ url: '/admin/maintenance/purge', method: 'post', data })
}

export interface RetimeField {
  field: string
  fieldLabel: string
  value: string
}

export interface RetimeLookupResult {
  bizType: string
  id: number
  label: string
  fields: RetimeField[]
}

export function retimeLookup(bizType: string, key: string) {
  return request<RetimeLookupResult>({
    url: '/admin/maintenance/retime/lookup',
    method: 'get',
    params: { bizType, key },
  })
}

export function retimeRecord(data: { bizType: string; id: number; field: string; value: string; reason: string }) {
  return request<{ id: number; field: string; value: string }>({
    url: '/admin/maintenance/retime',
    method: 'post',
    data,
  })
}
