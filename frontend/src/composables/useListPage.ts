import { computed, onActivated, onMounted, provide, reactive, ref, type InjectionKey, type Ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'

/**
 * 列表页错误态的注入键。
 *
 * `useListPage` 在页面 setup 里 `provide`，`ListPage` 骨架 `inject` —— 这样 50+ 个列表页
 * 不用逐个接 `:error` / `@retry` 就能拿到「加载失败 + 重试」入口；页面仍可用 `#error` 插槽覆盖。
 */
export const LIST_PAGE_STATE = Symbol('list-page-state') as InjectionKey<{
  error: Ref<string | null>
  retry: () => void
}>

export interface StatusTab {
  value: string
  labelKey?: string
  label?: string
  count?: number
}

export interface UseListPageOptions<T> {
  fetch: (params: Record<string, unknown>) => Promise<{ items: T[]; total: number }>
  exportFn?: (params: Record<string, unknown>) => Promise<void>
  defaultSize?: number
  defaultStatus?: string
  autoLoad?: boolean
  onLoaded?: (items: T[], total: number) => void
}

export function useListPage<T = unknown>(options: UseListPageOptions<T>) {
  const { t } = useI18n()
  const loading = ref(false)
  const items = ref<T[]>([]) as Ref<T[]>
  const total = ref(0)
  const error = ref<string | null>(null)

  const query = reactive<Record<string, unknown>>({
    page: 1,
    size: options.defaultSize ?? 20,
    q: '',
    status: options.defaultStatus ?? 'all',
    filters: {} as Record<string, unknown>,
    range: {} as Record<string, unknown>,
  })

  const statusTabs = ref<StatusTab[]>([])

  function buildParams(): Record<string, unknown> {
    const params: Record<string, unknown> = {
      page: query.page,
      size: query.size,
    }
    if (query.q) params.q = query.q
    if (query.status) params.status = query.status
    const filters = (query.filters ?? {}) as Record<string, unknown>
    for (const [k, v] of Object.entries(filters)) {
      if (v !== undefined && v !== null && v !== '') {
        params[`filters[${k}]`] = v
      }
    }
    const range = (query.range ?? {}) as Record<string, unknown>
    for (const [k, v] of Object.entries(range)) {
      if (v !== undefined && v !== null && v !== '') {
        params[`range[${k}]`] = v
      }
    }
    for (const [k, v] of Object.entries(query)) {
      if (['page', 'size', 'q', 'status', 'filters', 'range'].includes(k)) continue
      if (v !== undefined && v !== null && v !== '') params[k] = v
    }
    return params
  }

  function exportParams(): Record<string, unknown> {
    const p = buildParams()
    delete p.page
    delete p.size
    return p
  }

  let loadSeq = 0

  async function load() {
    const seq = ++loadSeq
    loading.value = true
    error.value = null
    try {
      const data = await options.fetch(buildParams())
      if (seq !== loadSeq) return
      items.value = data.items ?? []
      total.value = data.total ?? items.value.length
      options.onLoaded?.(items.value, total.value)
    } catch (e: unknown) {
      if (seq !== loadSeq) return
      const msg = e instanceof Error ? e.message : String(e)
      error.value = msg || t('common.message.loadFailed')
      // 瞬时失败保留上一批数据（stale-while-error），不再清空表格
    } finally {
      if (seq === loadSeq) loading.value = false
    }
  }

  function search() {
    query.page = 1
    void load()
  }

  function reset() {
    query.page = 1
    query.q = ''
    query.status = options.defaultStatus ?? 'all'
    query.filters = {}
    query.range = {}
    query.sort = ''
    void load()
  }

  function refresh() {
    void load()
  }

  function setPage(page: number) {
    query.page = page
    void load()
  }

  function setSize(size: number) {
    query.size = size
    query.page = 1
    void load()
  }

  function setStatus(status: string) {
    query.status = status
    query.page = 1
    void load()
  }

  /** 表头排序循环：升序→降序→取消（回到后端默认排序） */
  function onSortChange(e: { sortField?: string; order: 'ascending' | 'descending' | null }) {
    if (!e.sortField) return
    query.sort = e.order ? `${e.sortField}:${e.order === 'ascending' ? 'asc' : 'desc'}` : ''
    query.page = 1
    void load()
  }

  async function exportList() {
    if (!options.exportFn) return
    try {
      await options.exportFn(exportParams())
      ElMessage.success(t('common.message.exportSuccess'))
    } catch {
      /* http layer already notified */
    }
  }

  /**
   * 拉取状态页签计数并写回 `tabs`。
   *
   * 此前 47 个列表页各自手写同一段，且**「全部」口径已经分叉**：
   * - `admin/pages/UserList.vue` / `task/pages/TaskList.vue` 等 16 个页面把其余页签的
   *   计数**累加**当 `all`；
   * - `asset/pages/InventoryItemList.vue` 等用后端下发的 `data.all`。
   *
   * 后端所有 `…/counts` 端点都自己算好了 `all`（`data["all"] = sum(data.values())`，
   * 覆盖**全部状态**，包括没有对应页签的状态），所以**以后端为准**；只有端点没返回
   * `all` 时才回退到「其余页签求和」。累加口径在「DB 里有状态但没有页签」时会少算。
   *
   * 失败不抛（计数是可选增强），返回空对象。
   *
   * @param fetcher 返回 `{状态: 数量}` 的请求
   * @param tabs    要写入计数的页签数组（通常是页面自己的 `statusTabs.value`）
   * @returns 后端下发的原始计数对象（页面可能还要用 `lowStock` / `stagnant` 等额外键）
   */
  async function loadCounts(
    fetcher: () => Promise<Record<string, number> | undefined | null>,
    tabs: StatusTab[],
  ): Promise<Record<string, number>> {
    let data: Record<string, number> = {}
    try {
      data = (await fetcher()) ?? {}
    } catch {
      return {}
    }
    let sum = 0
    for (const tab of tabs) {
      if (tab.value === 'all') continue
      tab.count = Number(data[tab.value] ?? 0)
      sum += tab.count
    }
    const allTab = tabs.find((x) => x.value === 'all')
    if (allTab) allTab.count = data.all !== undefined ? Number(data.all) : sum
    return data
  }

  const pagination = computed(() => ({
    total: total.value,
    page: query.page as number,
    size: query.size as number,
  }))

  if (options.autoLoad !== false) {
    onMounted(() => {
      void load()
    })
    // refresh when a keep-alive tab is re-entered (skip the initial activation)
    let firstActivation = true
    onActivated(() => {
      if (firstActivation) {
        firstActivation = false
        return
      }
      void load()
    })
  }

  // 把错误态与重试入口下发给 ListPage 骨架（见 LIST_PAGE_STATE 注释）
  provide(LIST_PAGE_STATE, { error, retry: refresh })

  return {
    loading,
    items,
    total,
    error,
    query,
    statusTabs,
    pagination,
    buildParams,
    exportParams,
    load,
    search,
    reset,
    refresh,
    setPage,
    setSize,
    setStatus,
    onSortChange,
    exportList,
    loadCounts,
  }
}
