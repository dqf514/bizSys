import { request } from '@/api/http'

export interface RemoteOption {
  id: number | string
  label: string
  sub?: string
  [key: string]: unknown
}

/**
 * `ref_select` / 引用字段的远程候选源（0.53.0 整改：P2-1 / P2-13）。
 *
 * 后端 `GET /modelcenter/ref-options?ref=<kind>&q=` 统一按 `refs.KINDS` 查询
 * （与写入校验同一份引用定义），返回 `{code, name, sub}`。
 * 值仍是业务编码，提交后由 `refs.check_ref` 做硬引用校验。
 */
export const REF_KINDS = new Set([
  'project',
  'project_id', // 按 id 引用项目（发运单等 int 列；0.58.1 与后端 refs.KINDS 同步登记）
  'part',
  'asset',
  'supplier',
  'person',
  'plan',
  'tool',
  'clay_batch',
  'work_order',
  'fixture',
  'doc',
  'plate',
  'equipment',
  'ncr',
  'resource',
  'metrology_instrument',
  'metrology_agency',
  'check_template',
  'crm_batch',
  'task_id', // 按 id 引用任务（制造域工单/油泥批次/变更/检验单；0.62.0 与后端 refs.KINDS 同步登记）
])

interface OptionItem {
  code: string
  name: string
  sub?: string
}

export function hasRefOptions(ref: string): boolean {
  return Boolean(ref && REF_KINDS.has(ref))
}

export async function fetchRefOptions(ref: string, q: string): Promise<RemoteOption[]> {
  if (!hasRefOptions(ref)) return []
  try {
    const data = await request<{ items: OptionItem[] }>({
      url: '/modelcenter/ref-options',
      method: 'get',
      params: { ref, q },
      silent: true,
    })
    return (data.items ?? []).map((item) => ({
      id: item.code,
      label: item.name || item.code,
      sub: item.sub || '',
    }))
  } catch {
    return []
  }
}
