import { request } from '@/api/http'

export interface RemoteOption {
  id: number | string
  label: string
  sub?: string
  [key: string]: unknown
}

/**
 * `ref_select` 字段的远程候选源。
 *
 * 后端 `fieldspec.Field(kind="ref_select", ref="resource")` 只是**前端提示**：
 * 值仍是业务编码（`resource.legacy_code` / `instrument_no` / 机构 `code`），
 * 提交后由 `refs.check_ref` 做硬引用校验。这里把各 ref 映射到对应 options 端点。
 */
const URLS: Record<string, string> = {
  resource: '/asset/resources/options',
  metrology_instrument: '/asset/metrology/instruments/options',
  metrology_agency: '/asset/metrology/agencies/options',
  // B1b 起启用
  check_template: '/asset/metrology/check-templates/options',
  crm_batch: '/asset/metrology/crm-batches/options',
}

interface OptionItem {
  code: string
  name: string
  resourceCode?: string
  statusText?: string
  qualValidTo?: string
  usable?: boolean
}

export function hasRefOptions(ref: string): boolean {
  return Boolean(ref && URLS[ref])
}

export async function fetchRefOptions(ref: string, q: string): Promise<RemoteOption[]> {
  const url = URLS[ref]
  if (!url) return []
  try {
    const data = await request<{ items: OptionItem[] }>({ url, method: 'get', params: { q }, silent: true })
    return (data.items ?? []).map((item) => ({
      id: item.code,
      label: item.name || item.code,
      sub: item.resourceCode || item.statusText || item.qualValidTo || '',
    }))
  } catch {
    return []
  }
}
