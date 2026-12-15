import { download, request, toQuery } from './http'
import type { LedgerMeta, LedgerRow, LedgerTransitions, PageResult } from './types'

/**
 * 单据台账（模型中心 0.36.0）的九件套客户端。
 *
 * 后端 11 类单据（数模资产 / 刀路 / 扫描比对 / 油泥批次 / 油泥材料 / 工单 / 变更 / 增材 /
 * 涂装 / 齐套 / 外协）都由 `modelcenter/ledger.py::register_routes` 装配同一组端点：
 *
 * ```
 * GET    {path}                     列表
 * GET    {path}/counts              状态页签计数
 * GET    {path}/meta                表单元数据（状态词表 + 枚举 + 字段规格）
 * POST   {path}/export              按当前查询串导出
 * POST   {path}                     新建
 * GET    {path}/{id}                详情
 * PUT    {path}/{id}                编辑（不能改 status）
 * DELETE {path}/{id}                软删进回收站
 * GET    {path}/{id}/transitions    当前可走的边
 * POST   {path}/{id}/transition     人工流转
 * ```
 *
 * 域自己的额外端点（数模上传下载、变更单提交审批）不在这里，单独写在各域客户端里。
 */
export interface LedgerApi<T extends LedgerRow = LedgerRow> {
  list(params?: Record<string, unknown>): Promise<PageResult<T>>
  counts(): Promise<Record<string, number>>
  meta(): Promise<LedgerMeta>
  /** 导出走 `download()`（blob），文件名优先取后端 `Content-Disposition` */
  exportList(params?: Record<string, unknown>): Promise<void>
  create(payload: Record<string, unknown>): Promise<T>
  /** **不要在 payload 里带 `version`** —— 后端会把它当成普通字段覆盖乐观锁列 */
  update(id: number, payload: Record<string, unknown>): Promise<T>
  remove(id: number): Promise<{ id: number; deleted: boolean }>
  /**
   * 删除预演（0.53.0）：`DELETE …?dry_run=1` —— **不删任何东西**，只返回关联影响。
   * 后端在 `recycle.track()` 里拦下并抛 `ImpactPreview`，由异常处理器包成正常信封返回。
   */
  previewRemove(id: number): Promise<{
    dryRun: boolean
    impact: Array<{ table: string; column: string; label: string; count: number }>
  }>
  detail(id: number): Promise<T>
  /**
   * 当前可走的边。
   *
   * `silent=true` 用于「用户大概率没有流转权限」的场景：入口权限是
   * `require_any_perm(全部边权限 + :transition)`，无权限时这里必然 403，
   * 静默失败比弹一条「无权限」更合适（按钮本来就该是空的）。
   */
  transitions(id: number, silent?: boolean): Promise<LedgerTransitions>
  transition(id: number, action: string, values?: Record<string, unknown>): Promise<T>
}

/**
 * 造一个台账客户端。
 *
 * @param path 相对 `/api/v1` 的资源路径（如 `/mes/work-orders`）
 * @param exportName 导出文件名兜底（后端没给 `Content-Disposition` 时用）
 */
export function createLedgerApi<T extends LedgerRow = LedgerRow>(
  path: string,
  exportName: string,
): LedgerApi<T> {
  return {
    list: (params = {}) =>
      request<PageResult<T>>({ url: path, method: 'get', params: toQuery(params) }),
    counts: () => request<Record<string, number>>({ url: `${path}/counts`, method: 'get' }),
    meta: () => request<LedgerMeta>({ url: `${path}/meta`, method: 'get' }),
    exportList: (params = {}) =>
      download({ url: `${path}/export`, method: 'post', params: toQuery(params) }, `${exportName}.xlsx`),
    create: (payload) => request<T>({ url: path, method: 'post', data: payload }),
    update: (id, payload) => request<T>({ url: `${path}/${id}`, method: 'put', data: payload }),
    remove: (id) =>
      request<{ id: number; deleted: boolean }>({ url: `${path}/${id}`, method: 'delete' }),
    previewRemove: (id) =>
      request({
        url: `${path}/${id}`,
        method: 'delete',
        params: { dry_run: 1 },
      }),
    detail: (id) => request<T>({ url: `${path}/${id}`, method: 'get' }),
    transitions: (id, silent = false) =>
      request<LedgerTransitions>({ url: `${path}/${id}/transitions`, method: 'get', silent }),
    transition: (id, action, values = {}) =>
      request<T>({ url: `${path}/${id}/transition`, method: 'post', data: { action, values } }),
  }
}
