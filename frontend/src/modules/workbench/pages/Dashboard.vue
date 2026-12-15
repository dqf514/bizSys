<script setup lang="ts">
/**
 * 工作台（0.52.0：自定义看板）。
 *
 * - 用户可以建 **1–6 个看板**，每个看板放若干**卡片**（数据集），卡片可调宽度与顺序；
 * - 数据集来自 `datasets.ts`：既有工作台卡片 + 各业务域的列表数据集（每行带深链）；
 * - **无权限的数据集不出现在目录里**，看板也不会渲染没权限的卡片；
 * - 全部落用户偏好（`dash.index` + `dash.<看板 id>`），不建表。
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { Setting } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { updatePrefs } from '@/api/auth'
import DatasetCard from '../components/DatasetCard.vue'
import BoardsEditor from '../components/BoardsEditor.vue'
import { DATASET_MAP, defaultCards, permittedDatasets } from '../datasets'
import { boardTitle, parseBoards, serializeBoards, setActiveBoard, type BoardsState } from '../boards'

defineOptions({ name: 'Dashboard' })

const { t } = useI18n()
const auth = useAuthStore()

const hasPerm = (perm: string) => auth.hasPerm(perm)

const datasets = computed(() => permittedDatasets(hasPerm))
const allowedKeys = computed(() => new Set(datasets.value.map((d) => d.key)))

const boards = ref<BoardsState>({ active: '', boards: [] })

function reload() {
  boards.value = parseBoards(auth.user?.prefs as Record<string, unknown> | undefined, defaultCards(hasPerm))
}

reload()

// 重新登录 / 偏好刷新后重读
watch(
  () => auth.user?.prefs?.['dash.index'],
  () => reload(),
)

const activeBoard = computed(
  () => boards.value.boards.find((b) => b.id === boards.value.active) ?? boards.value.boards[0],
)

const visibleCards = computed(() =>
  (activeBoard.value?.cards ?? []).filter((c) => allowedKeys.value.has(c.dataset) && DATASET_MAP[c.dataset]),
)

const editorVisible = ref(false)

function persist(next: BoardsState) {
  boards.value = next
  const payload = serializeBoards(next)
  if (auth.user) auth.user.prefs = { ...(auth.user.prefs ?? {}), ...payload }
  void updatePrefs(payload).catch(() => {
    /* 偏好同步失败不影响本地使用 */
  })
}

function onSave(next: BoardsState) {
  persist(next)
}
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <div class="page-header">
      <div class="welcome">
        <h2 class="welcome-title">
          {{ t('workbench.welcome', { name: auth.user?.name || auth.user?.username || '' }) }}
        </h2>
        <p class="welcome-sub">{{ t('workbench.title') }}</p>
      </div>
      <el-button :icon="Setting" @click="editorVisible = true">{{ t('workbench.customize') }}</el-button>
    </div>

    <!-- 看板切换 -->
    <div v-if="boards.boards.length > 1" class="board-tabs">
      <button
        v-for="board in boards.boards"
        :key="board.id"
        type="button"
        class="board-tab"
        :class="{ active: board.id === activeBoard?.id }"
        @click="boards = setActiveBoard(boards, board.id)"
      >
        {{ boardTitle(board, t('workbench.board.defaultName')) }}
      </button>
    </div>

    <div class="widget-grid bs-stagger">
      <div
        v-for="(card, index) in visibleCards"
        :key="`${card.dataset}-${index}`"
        class="widget-cell"
        :class="`span-${card.span}`"
      >
        <component :is="DATASET_MAP[card.dataset]!.component" v-if="DATASET_MAP[card.dataset]!.kind === 'widget'" />
        <DatasetCard v-else :def="DATASET_MAP[card.dataset]!" />
      </div>
    </div>

    <el-empty v-if="!visibleCards.length" :description="t('workbench.board.empty')" />

    <BoardsEditor v-model="editorVisible" :state="boards" :datasets="datasets" @save="onSave" />
  </div>
</template>

<style scoped>
.page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--bs-space-3);
}

.welcome-title {
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.welcome-sub {
  margin-top: 4px;
  color: var(--bs-color-fg-muted);
}

.board-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  margin: var(--bs-space-3) 0;
}

.board-tab {
  padding: var(--bs-space-1) var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-bg-surface);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
}

.board-tab.active {
  border-color: var(--bs-color-primary);
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-primary);
}

.widget-grid {
  display: grid;
  grid-template-columns: repeat(12, 1fr);
  gap: var(--bs-space-4);
  align-items: stretch;
  margin-top: var(--bs-space-3);
}

.widget-cell {
  min-width: 0;
  grid-column: span 12;
}

@media (min-width: 960px) {
  .widget-cell.span-4 {
    grid-column: span 4;
  }

  .widget-cell.span-6 {
    grid-column: span 6;
  }

  .widget-cell.span-8 {
    grid-column: span 8;
  }
}
</style>
