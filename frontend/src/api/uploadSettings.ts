import { request } from './http'

/**
 * 全站上传设置中心（0.58.0）。
 *
 * 总设置（upload.global.*）+ 分项设置（upload.<module>.*，未设置继承总设置）；
 * 各上传模块的生效策略统一由后端 `app/common/upload_policy.py` 解析下发。
 */

export interface UploadModulePolicy {
  module: string
  labelKey: string
  noteKey: string
  allowedExt: string[]
  maxMb: number
  accept: string
  /** module | global | default | env —— 生效扩展名来自哪一层 */
  source: string
  /** 域内天花板（代码声明的安全/功能边界），null = 不限 */
  ceiling: string[] | null
  /** 域内产品硬上限（MB），null = 无 */
  sizeCapMb: number | null
  overrideExt?: string[] | null
  overrideMb?: number | null
  overridden?: boolean
}

export interface UploadGlobalSettings {
  configuredExt: string[] | null
  configuredMb: number | null
  envExt: string[]
  envMb: number
}

export interface UploadSettingsData {
  global: UploadGlobalSettings
  modules: UploadModulePolicy[]
}

export function getUploadSettings() {
  return request<UploadSettingsData>({ url: '/admin/upload-settings', method: 'get' })
}

export function updateUploadSettings(data: { allowedExt?: string[] | null; maxMb?: number | null }) {
  return request<UploadSettingsData>({ url: '/admin/upload-settings', method: 'put', data })
}

/** 仅登录：取某模块的生效策略（各页面上传组件拿 accept / 大小上限） */
export function getUploadPolicy(module: string) {
  return request<UploadModulePolicy>({
    url: '/admin/upload-settings/policy',
    method: 'get',
    params: { module },
  })
}

export function updateUploadModulePolicy(
  module: string,
  data: { allowedExt?: string[] | null; maxMb?: number | null },
) {
  return request<UploadModulePolicy>({
    url: `/admin/upload-settings/modules/${module}`,
    method: 'put',
    data,
  })
}

export function clearUploadModulePolicy(module: string) {
  return request<{ module: string; cleared: boolean }>({
    url: `/admin/upload-settings/modules/${module}`,
    method: 'delete',
  })
}