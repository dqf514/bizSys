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

export function downloadBackup(name: string) {
  return download({ url: `/admin/maintenance/backups/${encodeURIComponent(name)}/download`, method: 'get' }, name)
}

export function downloadBackupFiles(name: string) {
  const fileName = name.replace(/\.sql\.gz$/, '.files.tar.gz')
  return download({ url: `/admin/maintenance/backups/${encodeURIComponent(name)}/files/download`, method: 'get' }, fileName)
}

export function deleteBackup(name: string) {
  return request<null>({ url: `/admin/maintenance/backups/${encodeURIComponent(name)}`, method: 'delete' })
}

export function purgeData(data: { password: string; confirm: string; forceBackupSkip?: boolean }) {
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
