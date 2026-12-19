import { request } from '@/api/http'

/** 单条关联记录（形状由后端 `modelcenter/related.py` 约定；前端按形状渲染、不认识域语义） */
export interface RelatedItem {
  title: string
  subtitle?: string
  status?: string
  statusPrefix?: string
  link?: string
}

/** 关联记录分组（key → 前端文案 `common.ledger.relGroup_<key>`） */
export interface RelatedGroup {
  key: string
  items: RelatedItem[]
}

/**
 * 台账关联记录（0.78.0，列表查看统一 · 后续改造④）。
 *
 * 后端 `GET /modelcenter/related?kind=&id=`：kind 未登记 → `registered=false`
 * （前端不渲染关联区）；resolver 失败后端已降级为空 —— 前端再兜一层静默。
 */
export async function fetchRelated(kind: string, id: number): Promise<RelatedGroup[]> {
  if (!kind || !id) return []
  try {
    const data = await request<{ registered: boolean; groups: RelatedGroup[] }>({
      url: '/modelcenter/related',
      method: 'get',
      params: { kind, id },
      silent: true,
    })
    return data.registered ? (data.groups ?? []) : []
  } catch {
    return []
  }
}
