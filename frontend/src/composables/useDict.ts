import { ref, watch } from 'vue'
import { dictItems } from '@/api/admin'
import type { DictItemOption } from '@/api/types'
import { useI18n } from 'vue-i18n'

const cache = new Map<string, DictItemOption[]>()

/** drop cached dict items — one type precisely, or everything */
export function clearDictCache(type?: string) {
  if (type) cache.delete(type)
  else cache.clear()
}

export function useDict() {
  const { locale } = useI18n()

  async function load(type: string, force = false): Promise<DictItemOption[]> {
    if (!force && cache.has(type)) return cache.get(type)!
    try {
      const list = await dictItems(type)
      cache.set(type, list ?? [])
      return list ?? []
    } catch {
      return []
    }
  }

  function labelOf(item: DictItemOption): string {
    return locale.value === 'en-US' && item.labelEn ? item.labelEn : item.label
  }

  function optionsOf(list: DictItemOption[]) {
    return list.map((x) => ({ label: labelOf(x), value: x.value }))
  }

  async function options(type: string, force = false) {
    return optionsOf(await load(type, force))
  }

  function clearCache(type?: string) {
    clearDictCache(type)
  }

  return { load, options, labelOf, optionsOf, clearCache }
}

/** simple reactive dict options for a type */
export function useDictOptions(type: string) {
  const items = ref<DictItemOption[]>([])
  const loading = ref(false)
  const { load, labelOf } = useDict()
  const { locale } = useI18n()
  const opts = ref<{ label: string; value: string }[]>([])

  async function reload() {
    loading.value = true
    try {
      // load 返回原始项（含 labelEn/extra）；items 供页面按 value 反查标签
      items.value = await load(type)
      opts.value = items.value.map((x) => ({ label: labelOf(x), value: x.value }))
    } finally {
      loading.value = false
    }
  }

  void reload()
  // re-map labels when the locale changes (served from cache, no refetch)
  watch(locale, () => void reload())
  return { items, opts, loading, reload }
}
