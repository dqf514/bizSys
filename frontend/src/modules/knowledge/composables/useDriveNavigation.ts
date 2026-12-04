import { computed, ref } from 'vue'
import type { KnowledgeBrowseFolder, KnowledgeCategory, KnowledgeSpace } from '@/api/types'
import type { DriveLocation } from '../types'

/**
 * 文档中心的导航历史栈（前进 / 后退）。
 *
 * 位置由「空间 + 文件夹 + 分类」三元组唯一确定：`categoryId != null` 时落到「分类」页签，
 * 否则落到「文件」页签。每次 `applyLocation` 都会把页码重置为 1 并触发一次重新加载。
 */
export function useDriveNavigation(options: { load: () => unknown }) {
  const view = ref<'files' | 'categories'>('files')
  const spaceId = ref<number | null>(null)
  const folderId = ref<number | null>(null)
  const categoryId = ref<number | null>(null)
  const page = ref(1)

  const history = ref<DriveLocation[]>([{ spaceId: null, folderId: null, categoryId: null }])
  const historyIndex = ref(0)
  const canBack = computed(() => historyIndex.value > 0)
  const canForward = computed(() => historyIndex.value < history.value.length - 1)

  function applyLocation(loc: DriveLocation) {
    spaceId.value = loc.spaceId
    folderId.value = loc.folderId
    categoryId.value = loc.categoryId
    view.value = loc.categoryId != null ? 'categories' : 'files'
    page.value = 1
    void options.load()
  }

  function navigate(loc: DriveLocation) {
    history.value = history.value.slice(0, historyIndex.value + 1)
    history.value.push(loc)
    historyIndex.value = history.value.length - 1
    applyLocation(loc)
  }

  function goBack() {
    if (!canBack.value) return
    historyIndex.value -= 1
    const loc = history.value[historyIndex.value]
    if (loc) applyLocation(loc)
  }

  function goForward() {
    if (!canForward.value) return
    historyIndex.value += 1
    const loc = history.value[historyIndex.value]
    if (loc) applyLocation(loc)
  }

  function goSpace(s: KnowledgeSpace | null) {
    navigate({ spaceId: s?.id ?? null, folderId: null, categoryId: null })
  }

  function goFolder(f: KnowledgeBrowseFolder) {
    navigate({ spaceId: f.spaceId, folderId: f.id, categoryId: null })
  }

  function goCategory(c: KnowledgeCategory) {
    navigate({ spaceId: null, folderId: null, categoryId: c.id })
  }

  return {
    view,
    spaceId,
    folderId,
    categoryId,
    page,
    history,
    historyIndex,
    canBack,
    canForward,
    applyLocation,
    navigate,
    goBack,
    goForward,
    goSpace,
    goFolder,
    goCategory,
  }
}
