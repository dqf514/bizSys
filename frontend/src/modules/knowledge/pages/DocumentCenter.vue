<script setup lang="ts">
/**
 * 文档中心（微盘式布局）。
 *
 * B12：导航与呈现参考微盘 —— 左侧固定导航栏（搜索 / 文件·分类页签 / 最近查看 /
 * 我的空间 / 我分享的 / 置顶 / 共享），右侧主区为目录列表（子文件夹 + 文档混排，
 * 列：名称 / 最近更新 / 更新者 / 大小），支持列表·网格两种视图与前进后退。
 *
 * 分类不再作为独立导航入口（可选项，后期供企业门户展示制度文档），
 * 分类树在左栏「分类」页签内浏览，管理能力由页面内的分类管理抽屉承担。
 *
 * 结构：导航历史栈 / 上传 / 外部分享链接三块纯逻辑在 `composables/`，六个弹窗与抽屉
 * 在 `components/`；本页只保留左栏 + 主区 + 数据加载。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  ArrowLeft,
  ArrowRight,
  Document as DocIcon,
  Files,
  Folder as FolderIcon,
  Grid,
  List,
  Plus,
  Search,
  Upload,
} from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import ListTable from '@/components/list/ListTable.vue'
import type { ListColumn, SortChange } from '@/components/list/types'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import CategoryManager from '@/modules/knowledge/components/CategoryManager.vue'
import SpaceManager from '@/modules/knowledge/components/SpaceManager.vue'
import DocumentPermissionDrawer from '@/modules/knowledge/components/DocumentPermissionDrawer.vue'
import AclRuleDrawer from '@/modules/knowledge/components/AclRuleDrawer.vue'
import DocumentPreviewDrawer from '@/modules/knowledge/components/DocumentPreviewDrawer.vue'
import DocumentVersionDrawer from '@/modules/knowledge/components/DocumentVersionDrawer.vue'
import NewFolderDialog from '@/modules/knowledge/components/NewFolderDialog.vue'
import ShareLinkDialog from '@/modules/knowledge/components/ShareLinkDialog.vue'
import UploadDialog from '@/modules/knowledge/components/UploadDialog.vue'
import { useDocumentUpload } from '@/modules/knowledge/composables/useDocumentUpload'
import { useDriveNavigation } from '@/modules/knowledge/composables/useDriveNavigation'
import { useShareLink } from '@/modules/knowledge/composables/useShareLink'
import type { DriveOption, DriveRow } from '@/modules/knowledge/types'
import {
  browseKnowledge,
  createKnowledgeFolder,
  deleteKnowledgeDocument,
  deleteKnowledgeFolder,
  knowledgeFolderTree,
  listKnowledgeCategories,
  listKnowledgeDocuments,
  listKnowledgeSpaces,
  previewKnowledgeDocument,
  getFileHubItems,
  getFileHubCounts,
  getFileHubOverview,
} from '@/api/knowledge'
import { download, http } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import type {
  KnowledgeBrowseDocument,
  KnowledgeBrowseFolder,
  KnowledgeBrowseResult,
  KnowledgeCategory,
  KnowledgeDocument,
  KnowledgeFolder,
  KnowledgePreview,
  KnowledgeSpace,
  FileHubItem,
  FileHubOverview,
  FileHubResourceType,
} from '@/api/types'

defineOptions({ name: 'DocumentCenter' })

const { t } = useI18n()
const auth = useAuthStore()

const RECENT_KEY = 'bs.kb.recent'

/* ---------------- 基础数据 ---------------- */
const spaces = ref<KnowledgeSpace[]>([])
const categories = ref<KnowledgeCategory[]>([])
const folderTree = ref<KnowledgeFolder[]>([])
const loading = ref(false)

const currentUserId = computed(() => auth.user?.id ?? null)

/* ---------------- 视图状态 ---------------- */
const viewMode = ref<'list' | 'grid'>('list')
const keyword = ref('')
const sort = ref('updateTime')
const order = ref<'asc' | 'desc'>('desc')
const size = ref(50)

const browseResult = ref<KnowledgeBrowseResult | null>(null)
const folders = ref<KnowledgeBrowseFolder[]>([])
const docs = ref<KnowledgeBrowseDocument[]>([])
const total = ref(0)

/* ---------------- 导航历史（composable） ---------------- */
const {
  view,
  spaceId,
  folderId,
  categoryId,
  page,
  canBack,
  canForward,
  goBack,
  goForward,
  goSpace: baseGoSpace,
  goFolder: baseGoFolder,
  goCategory: baseGoCategory,
} = useDriveNavigation({ load })

/* ---------------- 左栏分组 ---------------- */
const mySpaces = computed(() =>
  spaces.value.filter((s) => s.type === 'personal' && s.ownerId === currentUserId.value),
)
const sharedByMe = computed(() =>
  spaces.value.filter((s) => s.type === 'shared' && s.ownerId === currentUserId.value),
)
const pinnedSpaces = computed(() => spaces.value.filter((s) => s.pinned))
/** 共享空间按归属部门分组（微盘的「共享」分组） */
const sharedGroups = computed(() => {
  const groups: { key: string; name: string; spaces: KnowledgeSpace[] }[] = []
  for (const s of spaces.value) {
    if (s.type !== 'shared' || s.ownerId === currentUserId.value) continue
    const key = s.deptName || s.ownerName || String(s.ownerId ?? '')
    let g = groups.find((x) => x.key === key)
    if (!g) {
      g = { key, name: key, spaces: [] }
      groups.push(g)
    }
    g.spaces.push(s)
  }
  return groups
})

const groups = reactive({ pinned: true, shared: true })

/* ---------------- 最近查看 ---------------- */
interface RecentDoc {
  id: number
  title: string
  updateTime: string
}
const recentDocs = ref<RecentDoc[]>([])

function loadRecent() {
  try {
    const raw = localStorage.getItem(RECENT_KEY)
    recentDocs.value = raw ? (JSON.parse(raw) as RecentDoc[]) : []
  } catch {
    recentDocs.value = []
  }
}

function pushRecent(doc: { id: number; title: string; updateTime?: string }) {
  const next: RecentDoc[] = [
    { id: doc.id, title: doc.title, updateTime: doc.updateTime ?? '' },
    ...recentDocs.value.filter((d) => d.id !== doc.id),
  ].slice(0, 8)
  recentDocs.value = next
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(next))
  } catch {
    /* 隐私模式忽略 */
  }
}

/* ---------------- 存储用量 ---------------- */
const storageUsed = computed(() => {
  const size = browseResult.value?.stats?.mySize ?? 0
  if (!size) return '0 B'
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  if (size < 1024 * 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`
  return `${(size / 1024 / 1024 / 1024).toFixed(2)} GB`
})
const myDocCount = computed(() => browseResult.value?.stats?.myDocCount ?? 0)

/* ---------------- 加载 ---------------- */
async function loadSpaces() {
  try {
    const data = await listKnowledgeSpaces()
    spaces.value = data.items ?? []
  } catch {
    spaces.value = []
  }
}

async function loadCategories() {
  try {
    const data = await listKnowledgeCategories()
    categories.value = data.items ?? []
  } catch {
    categories.value = []
  }
}

async function loadFolderTree() {
  if (!spaceId.value) {
    folderTree.value = []
    return
  }
  try {
    const data = await knowledgeFolderTree(spaceId.value)
    folderTree.value = data.items ?? []
  } catch {
    folderTree.value = []
  }
}

/* ---------------- 统一文件模式（文件中心 + 各业务域附件） ---------------- */
type HubRow = FileHubItem & { rowKey: string }

const hubMode = ref(false)
const hubSource = ref<'all' | 'kb' | 'attachment'>('all')
const hubDomain = ref('')
const hubRows = ref<HubRow[]>([])
const hubCounts = ref<Record<string, number>>({})
const overview = ref<FileHubOverview | null>(null)
const hubAclVisible = ref(false)
const hubAclPreset = ref<{
  resourceType: FileHubResourceType
  resourceId?: number
  resourceKey?: string
  label?: string
} | null>(null)

const hubColumns: ListColumn[] = [
  { prop: 'title', labelKey: 'knowledge.drive.fileName', minWidth: 260, slot: 'hubTitle' },
  { prop: 'domainLabel', labelKey: 'knowledge.hub.domainLabel', width: 150 },
  { prop: 'size', labelKey: 'knowledge.doc.size', width: 110, align: 'right', formatter: (r) => fmtSize(Number(r.size)) },
  { prop: 'ownerName', labelKey: 'knowledge.drive.updater', width: 120 },
  { prop: 'updateTime', labelKey: 'knowledge.drive.lastUpdate', width: 170 },
  { prop: 'ops', labelKey: 'common.action.operate', width: 210, fixed: 'right', slot: 'hubOps' },
]

const hubDomainOptions = computed(() => [
  { value: 'contract', label: t('knowledge.hub.domainContract') },
  { value: 'report', label: t('knowledge.hub.domainReport') },
  { value: 'metrology', label: t('knowledge.hub.domainMetrology') },
  { value: 'oa', label: t('knowledge.hub.domainOa') },
  { value: 'feedback', label: t('knowledge.hub.domainFeedback') },
  { value: 'partner', label: t('knowledge.hub.domainPartner') },
])

function goSpace(s: KnowledgeSpace | null) {
  hubMode.value = false
  baseGoSpace(s)
}

function goFolder(f: KnowledgeBrowseFolder) {
  hubMode.value = false
  baseGoFolder(f)
}

function goCategory(c: KnowledgeCategory) {
  hubMode.value = false
  baseGoCategory(c)
}

function enterHub() {
  if (view.value !== 'files') view.value = 'files'
  hubMode.value = true
  page.value = 1
  void load()
}

async function loadHub() {
  loading.value = true
  try {
    const params: Record<string, unknown> = {
      page: page.value,
      size: size.value,
      sort: sort.value,
      order: order.value,
      source: hubSource.value,
    }
    if (keyword.value) params.q = keyword.value
    if (hubDomain.value) params.domain = hubDomain.value
    const [data, counts] = await Promise.all([
      getFileHubItems(params),
      getFileHubCounts({ q: keyword.value || undefined, domain: hubDomain.value || undefined }),
    ])
    hubRows.value = (data.items ?? []).map((x) => ({ ...x, rowKey: `${x.kind}-${x.id}` }))
    total.value = data.total ?? 0
    hubCounts.value = counts ?? {}
    getFileHubOverview().then((o) => { overview.value = o }).catch(() => {})
  } catch {
    hubRows.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

async function openHubPreview(row: HubRow) {
  previewTitle.value = row.title
  previewData.value = null
  if (previewFileUrl.value) URL.revokeObjectURL(previewFileUrl.value)
  previewFileUrl.value = ''
  previewVisible.value = true
  if (row.kind === 'kb') {
    await loadPreview(row.id)
    return
  }
  try {
    const ext = (row.ext || '').toLowerCase()
    const resp = await http.get(`/knowledge/filehub/attachments/${row.domain}/${row.id}/preview`, {
      responseType: 'blob',
    })
    if (ext === 'pdf') {
      previewData.value = { kind: 'pdf', ext, text: '', url: '' }
      previewFileUrl.value = URL.createObjectURL(new Blob([resp.data], { type: 'application/pdf' }))
    } else if (['jpg', 'jpeg', 'png', 'gif', 'bmp', 'webp'].includes(ext)) {
      previewData.value = { kind: 'image', ext, text: '', url: '' }
      previewFileUrl.value = URL.createObjectURL(new Blob([resp.data], { type: row.ext }))
    } else if (['txt', 'md', 'csv', 'log', 'json'].includes(ext)) {
      const text = await (resp.data as Blob).text()
      previewData.value = { kind: 'text', ext, text: text.slice(0, 20000) }
    } else {
      previewData.value = { kind: 'none', text: '', message: t('knowledge.hub.previewFailTip') }
    }
  } catch {
    previewData.value = { kind: 'none', text: '', message: t('knowledge.hub.previewFailTip') }
  }
}

async function downloadHub(row: HubRow) {
  const url = row.kind === 'kb'
    ? `/knowledge/documents/${row.id}/download`
    : `/knowledge/filehub/attachments/${row.domain}/${row.id}/download`
  await download({ url, method: 'get' }, row.title)
}

function openHubAcl(row: HubRow) {
  if (row.kind === 'kb') {
    permRow.value = row as unknown as KnowledgeDocument
    permVisible.value = true
    return
  }
  hubAclPreset.value = {
    resourceType: 'attachment',
    resourceId: row.id,
    resourceKey: row.domain,
    label: `${row.title} (${row.domain})`,
  }
  hubAclVisible.value = true
}

async function load() {
  if (hubMode.value) {
    await loadHub()
    return
  }
  loading.value = true
  try {
    if (view.value === 'categories') {
      const params: Record<string, unknown> = { page: page.value, size: size.value }
      if (keyword.value) params.q = keyword.value
      if (categoryId.value) params.categoryId = categoryId.value
      const data = await listKnowledgeDocuments(params as never)
      folders.value = []
      docs.value = (data.items ?? []) as KnowledgeBrowseDocument[]
      total.value = data.total ?? 0
    } else {
      const params: Record<string, unknown> = {
        page: page.value,
        size: size.value,
        sort: sort.value,
        order: order.value,
      }
      if (keyword.value) params.q = keyword.value
      if (spaceId.value) params.spaceId = spaceId.value
      if (folderId.value) params.folderId = folderId.value
      const data = await browseKnowledge(params as never)
      browseResult.value = data
      folders.value = data.folders ?? []
      docs.value = data.documents?.items ?? []
      total.value = data.documents?.total ?? 0
    }
  } catch {
    folders.value = []
    docs.value = []
    total.value = 0
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  loadRecent()
  await Promise.all([loadSpaces(), loadCategories()])
  await load()
})

watch(spaceId, () => {
  void loadFolderTree()
})

function onSearch() {
  page.value = 1
  void load()
}

function clearSearch() {
  keyword.value = ''
  page.value = 1
  void load()
}

function switchView(v: 'files' | 'categories') {
  hubMode.value = false
  view.value = v
  page.value = 1
  void load()
}

function onCategoryClick(node: KnowledgeCategory) {
  goCategory(node)
}

function onSortChange(payload: SortChange) {
  if (!payload.sortField) return
  sort.value = payload.sortField
  order.value = payload.order === 'ascending' ? 'asc' : 'desc'
  page.value = 1
  void load()
}

/* ---------------- 面包屑 / 标题 ---------------- */
const crumbs = computed(() => {
  if (view.value === 'categories') {
    const cat = categories.value.find((c) => c.id === categoryId.value)
    return cat ? [{ id: cat.id, name: cat.name, kind: 'category' as const }] : []
  }
  const out: { id: number; name: string; kind: 'space' | 'folder' }[] = []
  if (spaceId.value && browseResult.value?.space) {
    out.push({ id: spaceId.value, name: browseResult.value.space.name, kind: 'space' })
  }
  for (const b of browseResult.value?.breadcrumb ?? []) {
    out.push({ id: b.id, name: b.name, kind: 'folder' })
  }
  return out
})

const currentTitle = computed(() => {
  if (hubMode.value) return t('knowledge.hub.hubTitle')
  if (view.value === 'categories') {
    const cat = categories.value.find((c) => c.id === categoryId.value)
    return cat?.name ?? t('knowledge.drive.allCategories')
  }
  if (folderId.value) {
    const last = crumbs.value[crumbs.value.length - 1]
    return last?.name ?? t('knowledge.drive.allFiles')
  }
  if (spaceId.value) return browseResult.value?.space?.name ?? t('knowledge.drive.allFiles')
  return t('knowledge.drive.allFiles')
})

/* ---------------- 行模型 ---------------- */
const rows = computed<DriveRow[]>(() => {
  const out: DriveRow[] = []
  for (const f of folders.value) {
    out.push({
      id: `f-${f.id}`,
      kind: 'folder',
      name: f.name,
      ext: '',
      updateTime: f.createTime,
      updater: '',
      size: 0,
      docCount: f.docCount,
      externalAccess: f.externalAccess,
      restricted: f.restricted,
      folder: f,
      document: null,
    })
  }
  for (const d of docs.value) {
    out.push({
      id: `d-${d.id}`,
      kind: 'document',
      name: d.title,
      ext: d.ext,
      updateTime: d.updateTime,
      updater: d.updaterName || d.ownerName,
      size: d.size,
      docCount: 0,
      externalAccess: d.externalAccess,
      restricted: d.restricted,
      folder: null,
      document: d,
    })
  }
  return out
})

function fmtSize(n: number) {
  if (!n) return '-'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(1)} MB`
}

const EXT_TONE: Record<string, string> = {
  pdf: 'var(--bs-color-semantic-danger)',
  doc: 'var(--bs-color-semantic-info)',
  docx: 'var(--bs-color-semantic-info)',
  wps: 'var(--bs-color-semantic-info)',
  xls: 'var(--bs-color-semantic-success)',
  xlsx: 'var(--bs-color-semantic-success)',
  et: 'var(--bs-color-semantic-success)',
  ppt: 'var(--bs-color-semantic-warning)',
  pptx: 'var(--bs-color-semantic-warning)',
  dps: 'var(--bs-color-semantic-warning)',
  zip: 'var(--bs-color-accent-purple)',
  rar: 'var(--bs-color-accent-purple)',
  '7z': 'var(--bs-color-accent-purple)',
  jpg: 'var(--bs-color-accent-cyan)',
  jpeg: 'var(--bs-color-accent-cyan)',
  png: 'var(--bs-color-accent-cyan)',
  gif: 'var(--bs-color-accent-cyan)',
  bmp: 'var(--bs-color-accent-cyan)',
  webp: 'var(--bs-color-accent-cyan)',
  txt: 'var(--bs-color-fg-secondary)',
  md: 'var(--bs-color-fg-secondary)',
  csv: 'var(--bs-color-fg-secondary)',
}

function toneOf(ext: string) {
  return EXT_TONE[(ext || '').toLowerCase()] || 'var(--bs-color-fg-muted)'
}

/* ---------------- 表格 ---------------- */
const columns = computed<ListColumn[]>(() => [
  {
    prop: 'name',
    labelKey: 'knowledge.drive.fileName',
    minWidth: 260,
    slot: 'name',
    sortable: view.value === 'files' ? 'name' : undefined,
  },
  {
    prop: 'updateTime',
    labelKey: 'knowledge.drive.lastUpdate',
    width: 170,
    sortable: view.value === 'files' ? 'updateTime' : undefined,
  },
  { prop: 'updater', labelKey: 'knowledge.drive.updater', width: 130 },
  {
    prop: 'size',
    labelKey: 'knowledge.doc.size',
    width: 110,
    align: 'right',
    sortable: view.value === 'files' ? 'size' : undefined,
    formatter: (row) => (row.kind === 'folder' ? '-' : fmtSize(Number(row.size))),
  },
  { prop: 'actions', labelKey: 'common.action.operate', width: 120, fixed: 'right', align: 'center', slot: 'actions' },
])

function folderActions(row: DriveRow): ActionItem[] {
  return [
    { key: 'enter', tip: 'knowledge.drive.enter', icon: 'FolderOpened' },
    { key: 'link', tip: 'knowledge.drive.shareLink', icon: 'Link', perm: 'knowledge:link:create' },
    {
      key: 'delete',
      tip: 'knowledge.doc.delete',
      icon: 'Delete',
      perm: 'knowledge:document:delete',
      dangerRequest: () => ({
        title: row.name,
        remove: () => deleteKnowledgeFolder(row.folder!.id),
        onDone: () => {
          void load()
        },
      }),
    },
  ]
}

function docActions(row: DriveRow): ActionItem[] {
  const caps = row.document?.caps
  const hasCap = (c: string) => !caps || caps.includes(c)
  return [
    ...(hasCap('preview') ? [{ key: 'preview', tip: 'knowledge.doc.preview', icon: 'View', perm: 'knowledge:preview' }] : []),
    ...(hasCap('preview') ? [{ key: 'versions', tip: 'knowledge.doc.versions', icon: 'CopyDocument', perm: 'knowledge:document:list' }] : []),
    { key: 'perm', tip: 'knowledge.doc.share', icon: 'Lock', perm: 'knowledge:document:share' },
    ...(hasCap('share') ? [{ key: 'link', tip: 'knowledge.drive.shareLink', icon: 'Link', perm: 'knowledge:link:create' }] : []),
    ...(hasCap('download') ? [{ key: 'download', tip: 'knowledge.doc.download', icon: 'Download', perm: 'knowledge:download' }] : []),
    {
      key: 'delete',
      tip: 'knowledge.doc.delete',
      icon: 'Delete',
      perm: 'knowledge:document:delete',
      dangerRequest: () => ({
        title: row.name,
        remove: () => deleteKnowledgeDocument(row.document!.id),
        onDone: () => {
          void load()
        },
      }),
    },
  ]
}

function onAction(key: string, row: DriveRow) {
  if (key === 'enter' && row.folder) {
    goFolder(row.folder)
    return
  }
  if (key === 'preview' && row.document) {
    void openPreview(row.document)
    return
  }
  if (key === 'versions' && row.document) {
    openVersions(row.document)
    return
  }
  if (key === 'perm' && row.document) {
    openPermissions(row.document)
    return
  }
  if (key === 'link') {
    openLinkDialog(row)
    return
  }
  if (key === 'download' && row.document) {
    void doDownload(row.document)
    return
  }
  if (key === 'delete') {
    void doDelete(row)
  }
}

function onRowClick(row: DriveRow) {
  if (row.kind === 'folder' && row.folder) goFolder(row.folder)
}

/* ---------------- 删除 ---------------- */
async function doDelete(row: DriveRow) {
  if (row.kind === 'folder' && row.folder) {
    try {
      await ElMessageBox.confirm(
        t('knowledge.drive.deleteFolderConfirm', { name: row.name }),
        t('common.action.confirm'),
        { type: 'warning' },
      )
    } catch {
      return
    }
    await deleteKnowledgeFolder(row.folder.id)
    ElMessage.success(t('common.message.deleteSuccess'))
  } else if (row.document) {
    try {
      await ElMessageBox.confirm(
        t('knowledge.doc.deleteConfirm', { title: row.name }),
        t('common.action.confirm'),
        { type: 'warning' },
      )
    } catch {
      return
    }
    await deleteKnowledgeDocument(row.document.id)
    ElMessage.success(t('common.message.deleteSuccess'))
  }
  await load()
}

/* ---------------- 下载 ---------------- */
async function doDownload(row: KnowledgeDocument) {
  await download(
    { url: `/knowledge/documents/${row.id}/download`, method: 'get' },
    row.title + (row.ext ? `.${row.ext}` : ''),
  )
}

/* ---------------- 上传（composable） ---------------- */
const {
  uploadVisible,
  uploadMode,
  uploadTitle,
  uploadSpaceId,
  uploadFolderId,
  uploadCategoryId,
  uploading,
  spaceOptions,
  openUpload,
  onSingleChange,
  onBatchChange,
  submitUpload,
} = useDocumentUpload({
  spaces,
  spaceId,
  folderId,
  categoryId,
  reload: load,
})

const categoryOptions = computed<DriveOption[]>(() => {
  const out: DriveOption[] = []
  const walk = (nodes: KnowledgeCategory[]) => {
    for (const n of nodes) {
      out.push({ label: n.name, value: n.id })
      if (n.children?.length) walk(n.children)
    }
  }
  walk(categories.value)
  return out
})

/* ---------------- 新建文件夹 ---------------- */
const folderVisible = ref(false)
const folderForm = reactive({ name: '', parentId: null as number | null, categoryId: null as number | null })

function openFolderDialog() {
  if (!spaceId.value) {
    ElMessage.warning(t('knowledge.doc.selectSpace'))
    return
  }
  folderForm.name = ''
  folderForm.parentId = folderId.value
  folderForm.categoryId = categoryId.value
  folderVisible.value = true
}

async function submitFolder() {
  if (!spaceId.value || !folderForm.name.trim()) return
  await createKnowledgeFolder({
    name: folderForm.name.trim(),
    space_id: spaceId.value,
    parent_id: folderForm.parentId,
    category_id: folderForm.categoryId,
  } as never)
  ElMessage.success(t('knowledge.category.saved'))
  folderVisible.value = false
  await load()
}

/* ---------------- 管理器弹层 ---------------- */
const categoryManagerVisible = ref(false)
const spaceManagerVisible = ref(false)

function onCreateCommand(cmd: string) {
  if (cmd === 'folder') openFolderDialog()
  else if (cmd === 'space') spaceManagerVisible.value = true
  else if (cmd === 'category') categoryManagerVisible.value = true
}

/* ---------------- 在线浏览 ---------------- */
const previewVisible = ref(false)
const previewData = ref<KnowledgePreview | null>(null)
const previewTitle = ref('')
const previewFileUrl = ref('')

async function loadPreview(docId: number) {
  try {
    const data = await previewKnowledgeDocument(docId)
    previewData.value = data
    // 图片与 PDF 都走 blob（直连 `/raw` 不带 Authorization 头）
    if (data.kind === 'image' || data.kind === 'pdf') {
      const resp = await http.get(`/knowledge/documents/${docId}/raw`, { responseType: 'blob' })
      previewFileUrl.value = URL.createObjectURL(new Blob([resp.data], { type: resp.data?.type || data.ext }))
    }
  } catch {
    previewData.value = { kind: 'none', text: '', message: t('knowledge.doc.previewUnsupported') }
  }
}

async function openPreview(row: KnowledgeDocument) {
  previewTitle.value = row.title
  previewData.value = null
  previewFileUrl.value = ''
  previewVisible.value = true
  pushRecent({ id: row.id, title: row.title, updateTime: row.updateTime })
  await loadPreview(row.id)
}

async function openRecent(doc: RecentDoc) {
  previewTitle.value = doc.title
  previewData.value = null
  previewFileUrl.value = ''
  previewVisible.value = true
  await loadPreview(doc.id)
}

function closePreview() {
  if (previewFileUrl.value) URL.revokeObjectURL(previewFileUrl.value)
  previewFileUrl.value = ''
}

/* ---------------- 版本 / 权限（抽屉自带加载逻辑） ---------------- */
const versionVisible = ref(false)
const versionRow = ref<KnowledgeDocument | null>(null)

function openVersions(row: KnowledgeDocument) {
  versionRow.value = row
  versionVisible.value = true
}

const permVisible = ref(false)
const permRow = ref<KnowledgeDocument | null>(null)

function openPermissions(row: KnowledgeDocument) {
  permRow.value = row
  permVisible.value = true
}

/* ---------------- 外部分享链接（composable） ---------------- */
const {
  linkVisible,
  linkTarget,
  linkPerm,
  linkExpireDays,
  linkRequirePhone,
  linkResult,
  openLinkDialog,
  submitLink,
  copyLink,
} = useShareLink({ reload: load })
</script>

<template>
  <div class="bs-page bs-page--fill drive">
    <!-- 左栏：微盘式导航 -->
    <aside class="drive-side">
      <el-input
        v-model="keyword"
        :placeholder="t('knowledge.drive.searchPlaceholder')"
        clearable
        class="drive-search"
        @keyup.enter="onSearch()"
        @clear="clearSearch()"
      >
        <template #prefix>
          <el-icon><Search /></el-icon>
        </template>
      </el-input>

      <div class="drive-tabs">
        <button
          type="button"
          class="drive-tab"
          :class="{ active: view === 'files' }"
          @click="switchView('files')"
        >
          {{ t('knowledge.drive.filesTab') }}
        </button>
        <button
          type="button"
          class="drive-tab"
          :class="{ active: view === 'categories' }"
          @click="switchView('categories')"
        >
          {{ t('knowledge.drive.categoriesTab') }}
        </button>
      </div>

      <div v-if="view === 'files'" class="drive-nav">
        <section v-if="recentDocs.length" class="drive-group">
          <div class="drive-group-title">{{ t('knowledge.drive.recent') }}</div>
          <div
            v-for="d in recentDocs"
            :key="d.id"
            class="drive-item"
            role="button"
            tabindex="0"
            @click="openRecent(d)"
            @keydown.enter.prevent="openRecent(d)"
            @keydown.space.prevent="openRecent(d)"
          >
            <el-icon class="drive-item-icon"><DocIcon /></el-icon>
            <span class="drive-item-text">{{ d.title }}</span>
          </div>
        </section>

        <section class="drive-group">
          <div
            class="drive-item"
            :class="{ active: hubMode }"
            role="button"
            tabindex="0"
            @click="enterHub"
            @keydown.enter.prevent="enterHub"
            @keydown.space.prevent="enterHub"
          >
            <el-icon class="drive-item-icon"><FolderIcon /></el-icon>
            <span class="drive-item-text">{{ t('knowledge.hub.unifiedNav') }}</span>
            <el-tag v-if="hubMode && hubCounts.all !== undefined" size="small" round class="hub-count-tag">
              {{ hubCounts.all }}
            </el-tag>
          </div>
        </section>

        <section class="drive-group">
          <div
            class="drive-item"
            :class="{ active: !hubMode && !spaceId && !folderId }"
            role="button"
            tabindex="0"
            @click="goSpace(null)"
            @keydown.enter.prevent="goSpace(null)"
            @keydown.space.prevent="goSpace(null)"
          >
            <el-icon class="drive-item-icon"><Files /></el-icon>
            <span class="drive-item-text">{{ t('knowledge.drive.allFiles') }}</span>
          </div>
        </section>

        <section v-if="mySpaces.length" class="drive-group">
          <div class="drive-group-title">{{ t('knowledge.drive.mySpaces') }}</div>
          <div
            v-for="s in mySpaces"
            :key="s.id"
            class="drive-item"
            :class="{ active: spaceId === s.id }"
            role="button"
            tabindex="0"
            @click="goSpace(s)"
            @keydown.enter.prevent="goSpace(s)"
            @keydown.space.prevent="goSpace(s)"
          >
            <el-icon class="drive-item-icon"><FolderIcon /></el-icon>
            <span class="drive-item-text">{{ s.name }}</span>
          </div>
        </section>

        <section v-if="sharedByMe.length" class="drive-group">
          <div class="drive-group-title">{{ t('knowledge.drive.sharedByMe') }}</div>
          <div
            v-for="s in sharedByMe"
            :key="s.id"
            class="drive-item"
            :class="{ active: spaceId === s.id }"
            role="button"
            tabindex="0"
            @click="goSpace(s)"
            @keydown.enter.prevent="goSpace(s)"
            @keydown.space.prevent="goSpace(s)"
          >
            <el-icon class="drive-item-icon"><FolderIcon /></el-icon>
            <span class="drive-item-text">{{ s.name }}</span>
          </div>
        </section>

        <section v-if="pinnedSpaces.length" class="drive-group">
          <div
            class="drive-group-title"
            role="button"
            tabindex="0"
            :aria-expanded="groups.pinned"
            @click="groups.pinned = !groups.pinned"
            @keydown.enter.prevent="groups.pinned = !groups.pinned"
            @keydown.space.prevent="groups.pinned = !groups.pinned"
          >
            {{ t('knowledge.drive.pinned') }}
          </div>
          <div v-show="groups.pinned">
            <div
              v-for="s in pinnedSpaces"
              :key="s.id"
              class="drive-item"
              :class="{ active: spaceId === s.id }"
              role="button"
            tabindex="0"
            @click="goSpace(s)"
            @keydown.enter.prevent="goSpace(s)"
            @keydown.space.prevent="goSpace(s)"
            >
              <el-icon class="drive-item-icon"><FolderIcon /></el-icon>
              <span class="drive-item-text">{{ s.name }}</span>
            </div>
          </div>
        </section>

        <section v-if="sharedGroups.length" class="drive-group">
          <div
            class="drive-group-title"
            role="button"
            tabindex="0"
            :aria-expanded="groups.shared"
            @click="groups.shared = !groups.shared"
            @keydown.enter.prevent="groups.shared = !groups.shared"
            @keydown.space.prevent="groups.shared = !groups.shared"
          >
            {{ t('knowledge.drive.shared') }}
          </div>
          <div v-show="groups.shared">
            <div v-for="g in sharedGroups" :key="g.key" class="drive-subgroup">
              <div class="drive-subgroup-title">{{ g.name }}</div>
              <div
                v-for="s in g.spaces"
                :key="s.id"
                class="drive-item"
                :class="{ active: spaceId === s.id }"
                role="button"
            tabindex="0"
            @click="goSpace(s)"
            @keydown.enter.prevent="goSpace(s)"
            @keydown.space.prevent="goSpace(s)"
              >
                <el-icon class="drive-item-icon"><FolderIcon /></el-icon>
                <span class="drive-item-text">{{ s.name }}</span>
              </div>
            </div>
          </div>
        </section>
      </div>

      <div v-else class="drive-nav">
        <el-tree
          :data="categories"
          node-key="id"
          :props="{ label: 'name', children: 'children' }"
          :expand-on-click-node="false"
          highlight-current
          :default-expanded-keys="categoryId ? [categoryId] : []"
          @node-click="onCategoryClick"
        />
        <el-empty v-if="!categories.length" :description="t('knowledge.common.empty')" :image-size="60" />
      </div>

      <div class="drive-side-foot">
        <el-button
          v-permission="'knowledge:category:edit'"
          link
          type="primary"
          @click="categoryManagerVisible = true"
        >
          {{ t('knowledge.drive.categoryManage') }}
        </el-button>
        <el-button
          v-permission="'knowledge:space:edit'"
          link
          type="primary"
          @click="spaceManagerVisible = true"
        >
          {{ t('knowledge.drive.spaceManage') }}
        </el-button>
        <div class="drive-usage">
          {{ t('knowledge.drive.storageUsage', { size: storageUsed, count: myDocCount }) }}
        </div>
      </div>
    </aside>

    <!-- 主区 -->
    <section class="drive-main">
      <header class="drive-head">
        <div class="drive-head-left">
          <el-button-group>
            <el-button :icon="ArrowLeft" :disabled="!canBack" :aria-label="t('knowledge.drive.back')" @click="goBack()" />
            <el-button :icon="ArrowRight" :disabled="!canForward" :aria-label="t('knowledge.drive.forward')" @click="goForward()" />
          </el-button-group>
          <el-breadcrumb separator="/">
            <el-breadcrumb-item v-for="c in crumbs" :key="`${c.kind}-${c.id}`">
              <button
                type="button"
                class="drive-crumb-link"
                @click="
                  c.kind === 'space'
                    ? goSpace(spaces.find((s) => s.id === c.id) ?? null)
                    : c.kind === 'category'
                      ? goCategory(categories.find((x) => x.id === c.id)!)
                      : goFolder({ id: c.id, spaceId: spaceId ?? 0 } as KnowledgeBrowseFolder)
                "
              >
                {{ c.name }}
              </button>
            </el-breadcrumb-item>
          </el-breadcrumb>
          <span class="drive-title">{{ currentTitle }}</span>
        </div>
        <div class="drive-head-right">
          <template v-if="hubMode">
            <el-radio-group v-model="hubSource" size="small" @change="page = 1; load()">
              <el-radio-button value="all">{{ t('knowledge.hub.sourceAll') }}</el-radio-button>
              <el-radio-button value="kb">{{ t('knowledge.hub.sourceKb') }}</el-radio-button>
              <el-radio-button value="attachment">{{ t('knowledge.hub.sourceAttachment') }}</el-radio-button>
            </el-radio-group>
            <el-select v-model="hubDomain" clearable size="small" style="width: 150px" :placeholder="t('knowledge.hub.domainFilter')" @change="page = 1; load()">
              <el-option v-for="d in hubDomainOptions" :key="d.value" :label="d.label" :value="d.value" />
            </el-select>
          </template>
          <el-dropdown v-else @command="(c: string) => (c === 'single' || c === 'batch') && openUpload(c)">
            <el-button type="primary" :icon="Upload">
              {{ t('knowledge.doc.upload') }}
              <el-icon class="el-icon--right"><ArrowRight /></el-icon>
            </el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="single">{{ t('knowledge.doc.upload') }}</el-dropdown-item>
                <el-dropdown-item command="batch">{{ t('knowledge.doc.uploadBatch') }}</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <el-dropdown v-if="!hubMode" @command="onCreateCommand">
            <el-button :icon="Plus">{{ t('knowledge.drive.create') }}</el-button>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="folder">{{ t('knowledge.common.newFolder') }}</el-dropdown-item>
                <el-dropdown-item command="space">{{ t('knowledge.space.create') }}</el-dropdown-item>
                <el-dropdown-item command="category">{{ t('knowledge.drive.categoryManage') }}</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
          <el-radio-group v-if="!hubMode" v-model="viewMode" size="small">
            <el-radio-button value="list" :aria-label="t('knowledge.drive.listMode')">
              <el-icon><List /></el-icon>
            </el-radio-button>
            <el-radio-button value="grid" :aria-label="t('knowledge.drive.gridMode')">
              <el-icon><Grid /></el-icon>
            </el-radio-button>
          </el-radio-group>
        </div>
      </header>

      <div class="drive-body">
        <template v-if="hubMode">
          <div v-if="overview" class="hub-kpi">
            <div class="hub-kpi-item">
              <span class="hub-kpi-label">{{ t('knowledge.hub.storageLabel') }}</span>
              <span class="hub-kpi-value">{{ overview.storage.mode.toUpperCase() }}</span>
            </div>
            <div v-if="overview.storage.freeGb" class="hub-kpi-item">
              <span class="hub-kpi-label">{{ t('knowledge.settings.freeSpace') }}</span>
              <span class="hub-kpi-value">{{ overview.storage.freeGb }} / {{ overview.storage.totalGb }} GB</span>
            </div>
            <div v-if="overview.acl" class="hub-kpi-item">
              <span class="hub-kpi-label">{{ t('knowledge.hub.aclRulesLabel') }}</span>
              <span class="hub-kpi-value">{{ overview.acl.ruleCount }}</span>
            </div>
            <div v-if="overview.acl" class="hub-kpi-item">
              <span class="hub-kpi-label">{{ t('knowledge.hub.linksLabel') }}</span>
              <span class="hub-kpi-value">{{ overview.acl.activeLinks }}</span>
            </div>
          </div>
          <ListTable
            :columns="hubColumns"
            :data="hubRows"
            :loading="loading"
            :total="total"
            :page="page"
            :size="size"
            row-key="rowKey"
            @update:page="(v: number) => { page = v; load() }"
            @update:size="(v: number) => { size = v; page = 1; load() }"
          >
            <template #hubTitle="{ row }">
              <el-button link type="primary" @click="openHubPreview(row as HubRow)">{{ row.title }}</el-button>
            </template>
            <template #hubOps="{ row }">
              <div class="hub-ops">
                <el-button v-if="row.caps?.includes('preview')" link type="primary" size="small" @click="openHubPreview(row as HubRow)">
                  {{ t('knowledge.hub.preview') }}
                </el-button>
                <el-button v-if="row.caps?.includes('download')" link type="primary" size="small" @click="downloadHub(row as HubRow)">
                  {{ t('knowledge.hub.download') }}
                </el-button>
                <el-button link type="primary" size="small" @click="openHubAcl(row as HubRow)">
                  {{ t('knowledge.hub.configureAcl') }}
                </el-button>
              </div>
            </template>
          </ListTable>
        </template>

        <ListTable
          v-else-if="viewMode === 'list'"
          :columns="columns"
          :data="rows"
          :loading="loading"
          :total="total"
          :page="page"
          :size="size"
          row-key="id"
          height="100%"
          @row-click="(r: Record<string, unknown>) => onRowClick(r as unknown as DriveRow)"
          @sort-change="onSortChange"
          @update:page="(v: number) => { page = v; load() }"
          @update:size="(v: number) => { size = v; page = 1; load() }"
        >
          <template #name="{ row }">
            <div class="drive-name">
              <el-icon v-if="row.kind === 'folder'" class="drive-icon drive-icon-folder">
                <FolderIcon />
              </el-icon>
              <span
                v-else
                class="drive-icon drive-icon-file"
                :style="{ color: toneOf(String(row.ext || '')) }"
              >
                {{ (row.ext || 'file').slice(0, 3).toUpperCase() }}
              </span>
              <span class="drive-name-text">{{ row.name }}</span>
              <el-tag v-if="row.externalAccess" size="small" type="warning" class="drive-tag">
                {{ t('knowledge.drive.externalAccess') }}
              </el-tag>
              <el-tag v-if="row.restricted" size="small" type="info" class="drive-tag">
                {{ t('knowledge.drive.restricted') }}
              </el-tag>
              <span v-if="row.kind === 'folder'" class="drive-count">
                {{ t('knowledge.drive.itemCount', { count: row.docCount }) }}
              </span>
            </div>
          </template>
          <template #actions="{ row }">
            <ActionBar
              :actions="row.kind === 'folder' ? folderActions(row) : docActions(row)"
              :max-inline="3"
              @select="(key: string) => onAction(key, row)"
            />
          </template>
        </ListTable>

        <div v-else v-loading="loading" class="drive-grid">
          <el-empty v-if="!rows.length" :description="t('knowledge.common.empty')" />
          <article
            v-for="row in rows"
            :key="row.id"
            class="drive-card"
            role="button"
            tabindex="0"
            @click="onRowClick(row)"
            @keydown.enter.prevent="onRowClick(row)"
            @keydown.space.prevent="onRowClick(row)"
          >
            <div class="drive-card-head">
              <el-icon v-if="row.kind === 'folder'" class="drive-icon drive-icon-folder">
                <FolderIcon />
              </el-icon>
              <span
                v-else
                class="drive-icon drive-icon-file"
                :style="{ color: toneOf(String(row.ext || '')) }"
              >
                {{ (row.ext || 'file').slice(0, 3).toUpperCase() }}
              </span>
              <span class="drive-name-text">{{ row.name }}</span>
            </div>
            <div class="drive-card-meta">
              <span>{{ row.updateTime }}</span>
              <span>{{ row.kind === 'folder' ? '-' : fmtSize(row.size) }}</span>
            </div>
            <div class="drive-card-foot">
              <el-tag v-if="row.externalAccess" size="small" type="warning">
                {{ t('knowledge.drive.externalAccess') }}
              </el-tag>
              <el-tag v-if="row.restricted" size="small" type="info">
                {{ t('knowledge.drive.restricted') }}
              </el-tag>
              <ActionBar
                :actions="row.kind === 'folder' ? folderActions(row) : docActions(row)"
                :max-inline="3"
                @select="(key: string) => onAction(key, row)"
              />
            </div>
          </article>
          <div v-if="total > size" class="drive-grid-pager">
            <el-pagination
              :current-page="page"
              :page-size="size"
              :total="total"
              layout="prev, pager, next"
              background
              @current-change="(v: number) => { page = v; load() }"
            />
          </div>
        </div>
      </div>
    </section>
  </div>

  <!-- 上传 -->
  <UploadDialog
    v-model:visible="uploadVisible"
    v-model:doc-title="uploadTitle"
    v-model:space-id="uploadSpaceId"
    v-model:folder-id="uploadFolderId"
    v-model:category-id="uploadCategoryId"
    :mode="uploadMode"
    :uploading="uploading"
    :space-options="spaceOptions"
    :folder-tree="folderTree"
    :category-options="categoryOptions"
    @single-change="onSingleChange"
    @batch-change="onBatchChange"
    @submit="submitUpload()"
  />

  <!-- 新建文件夹 -->
  <NewFolderDialog
    v-model:visible="folderVisible"
    :name="folderForm.name"
    :parent-id="folderForm.parentId"
    :category-id="folderForm.categoryId"
    :folder-tree="folderTree"
    :category-options="categoryOptions"
    @update:name="folderForm.name = $event"
    @update:parent-id="folderForm.parentId = $event"
    @update:category-id="folderForm.categoryId = $event"
    @submit="submitFolder()"
  />

  <!-- 外部分享链接 -->
  <ShareLinkDialog
    v-model:visible="linkVisible"
    v-model:perm="linkPerm"
    v-model:expire-days="linkExpireDays"
    v-model:require-phone="linkRequirePhone"
    :target="linkTarget"
    :result="linkResult"
    @submit="submitLink()"
    @copy="copyLink()"
  />

  <!-- 在线浏览 -->
  <DocumentPreviewDrawer
    v-model:visible="previewVisible"
    :title="previewTitle"
    :data="previewData"
    :file-url="previewFileUrl"
    @closed="closePreview"
  />

  <!-- 版本历史 -->
  <DocumentVersionDrawer
    v-model:visible="versionVisible"
    :document="versionRow"
    @changed="load()"
  />

  <!-- 权限与分享 -->
  <DocumentPermissionDrawer
    v-model:visible="permVisible"
    :document="permRow"
  />
  <AclRuleDrawer v-model:visible="hubAclVisible" :rule="null" :preset-target="hubAclPreset" />

  <!-- 分类管理 -->
  <CategoryManager
    v-model="categoryManagerVisible"
    @changed="loadCategories(); load()"
  />

  <!-- 空间管理 -->
  <SpaceManager v-model="spaceManagerVisible" @changed="loadSpaces(); load()" />
</template>

<style scoped>
/* 根容器：左右两栏（微盘式）。
   注意 `.bs-page` 基类是 `flex-direction: column`，这里必须显式改回 row，
   否则左栏会被当成纵向排列、主区落到下方。 */
.drive {
  display: flex;
  flex-direction: row;
  align-items: stretch;
  gap: 0;
  padding: 0;
  overflow: hidden;
  height: 100%;
  min-height: 0;
}

/* ---------------- 左栏 ---------------- */
.drive-side {
  width: 260px;
  flex: 0 0 260px;
  display: flex;
  flex-direction: column;
  min-width: 0;
  height: 100%;
  min-height: 0;
  overflow: hidden;
  padding: var(--bs-space-3) var(--bs-space-2);
  border-right: 1px solid var(--bs-color-border-subtle);
  background: var(--bs-color-bg-surface);
}

.drive-search {
  flex: none;
  margin-bottom: var(--bs-space-2);
}

.drive-tabs {
  flex: none;
  display: flex;
  gap: var(--bs-space-1);
  padding-bottom: var(--bs-space-2);
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.drive-tab {
  flex: 1;
  padding: var(--bs-space-1) 0;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
  background: transparent;
  border: none;
  border-radius: var(--bs-radius-sm);
  cursor: pointer;
}

.drive-tab:hover {
  background: var(--bs-color-fill-hover);
}

.drive-tab.active {
  color: var(--bs-color-brand-primary);
  background: var(--bs-color-brand-primary-soft);
  font-weight: 600;
}

/* 导航区：唯一可滚动的一段，与页脚互不重叠 */
.drive-nav {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overflow-x: hidden;
  padding: var(--bs-space-2) 0;
}

.drive-group {
  margin-bottom: var(--bs-space-3);
}

.drive-group-title {
  padding: var(--bs-space-1) var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  cursor: pointer;
  user-select: none;
}

.drive-subgroup {
  margin-bottom: var(--bs-space-2);
}

.drive-subgroup-title {
  padding: var(--bs-space-1) var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.drive-crumb-link {
  padding: 0;
  border: none;
  background: transparent;
  color: var(--bs-color-fg-link);
  cursor: pointer;
}

.drive-item {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  padding: var(--bs-space-2);
  border-radius: var(--bs-radius-sm);
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  line-height: 1.5;
  cursor: pointer;
}

.drive-item:hover {
  background: var(--bs-color-fill-hover);
}

.drive-item.active {
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-brand-primary);
  font-weight: 600;
}

.drive-item-icon {
  flex: none;
  color: var(--bs-color-fg-muted);
}

.drive-item-text {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.drive-side-foot {
  flex: none;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--bs-space-2);
  padding-top: var(--bs-space-2);
  border-top: 1px solid var(--bs-color-border-subtle);
}

.drive-usage {
  width: 100%;
  padding: var(--bs-space-1) 0 0;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

/* ---------------- 主区 ---------------- */
.drive-main {
  flex: 1 1 auto;
  min-width: 0;
  min-height: 0;
  height: 100%;
  display: flex;
  flex-direction: column;
  padding: var(--bs-layout-content-padding);
}

.drive-head {
  flex: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-3);
  flex-wrap: wrap;
  margin-bottom: var(--bs-space-3);
}

.drive-head-left {
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
  min-width: 0;
}

.drive-head-right {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.drive-title {
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.drive-body {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
}

/* ---------------- 行内容 ---------------- */
.drive-name {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  min-width: 0;
}

.drive-icon-folder {
  flex: none;
  color: var(--bs-color-brand-primary);
}

.drive-icon-file {
  flex: none;
  width: 22px;
  text-align: center;
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 700;
}

.drive-name-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.drive-tag {
  flex: none;
}

.drive-count {
  flex: none;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

/* ---------------- 网格视图 ---------------- */
.drive-grid {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: var(--bs-space-3);
  align-content: start;
}

.drive-card {
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  cursor: pointer;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.drive-card:hover {
  border-color: var(--bs-color-brand-primary);
}

.drive-card-head {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  min-width: 0;
}

.drive-card-meta {
  display: flex;
  justify-content: space-between;
  gap: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.drive-card-foot {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  min-height: 20px;
}

.drive-grid-pager {
  grid-column: 1 / -1;
  display: flex;
  justify-content: center;
  padding: var(--bs-space-2) 0;
}

@media (max-width: 767px) {
  .drive {
    flex-direction: column;
    height: auto;
    overflow: auto;
  }

  .drive-side {
    width: 100%;
    flex: 0 0 auto;
    height: auto;
    border-right: none;
    border-bottom: 1px solid var(--bs-color-border-subtle);
    max-height: 40vh;
  }

  .drive-main {
    height: auto;
    padding: var(--bs-space-3);
    min-height: 60vh;
  }
}
.hub-kpi {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-3);
  margin-bottom: var(--bs-space-2);
}

.hub-kpi-item {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  padding: var(--bs-space-2) var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  font-size: var(--bs-typography-font-size-xs);
}

.hub-kpi-label {
  color: var(--bs-color-fg-muted);
}

.hub-kpi-value {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.hub-ops {
  display: flex;
  gap: var(--bs-space-1);
}

.hub-count-tag {
  margin-left: auto;
}
</style>
