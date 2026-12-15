<script setup lang="ts">
/**
 * 工作台看板编辑器（0.52.0）。
 *
 * - **看板**：新建 / 重命名 / 删除 / 设为当前（1–6 个）；
 * - **卡片**：从数据集目录添加（只列有权限的）、删除、上下调序、调整宽度（1/3 · 1/2 · 2/3 · 整行）。
 *
 * 纯编辑草稿，点「保存」才写回用户偏好。
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import {
  MAX_BOARDS,
  MAX_CARDS,
  addBoard,
  addCard,
  boardTitle,
  moveCard,
  removeBoard,
  removeCard,
  renameBoard,
  setActiveBoard,
  setCardSpan,
  type BoardsState,
  type Span,
} from '../boards'
import type { DatasetDef } from '../datasets'

defineOptions({ name: 'BoardsEditor' })

const props = defineProps<{
  modelValue: boolean
  state: BoardsState
  datasets: DatasetDef[]
}>()

const emit = defineEmits<{
  'update:modelValue': [boolean]
  save: [BoardsState]
}>()

const { t } = useI18n()

const SPANS: Array<{ value: Span; labelKey: string }> = [
  { value: 4, labelKey: 'workbench.board.spanThird' },
  { value: 6, labelKey: 'workbench.board.spanHalf' },
  { value: 8, labelKey: 'workbench.board.spanTwoThirds' },
  { value: 12, labelKey: 'workbench.board.spanFull' },
]

const draft = ref<BoardsState>({ active: '', boards: [] })
const picked = ref('')

watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    draft.value = JSON.parse(JSON.stringify(props.state)) as BoardsState
    picked.value = ''
  },
)

const current = computed(() => draft.value.boards.find((b) => b.id === draft.value.active) ?? draft.value.boards[0])

const datasetMap = computed(() => Object.fromEntries(props.datasets.map((d) => [d.key, d])))

const available = computed(() => {
  const used = new Set(current.value?.cards.map((c) => c.dataset) ?? [])
  return props.datasets.filter((d) => !used.has(d.key))
})

function labelOf(key: string) {
  const def = datasetMap.value[key]
  return def ? t(def.labelKey) : key
}

function onAddBoard() {
  if (draft.value.boards.length >= MAX_BOARDS) {
    ElMessage.warning(t('workbench.board.limitBoards', { max: MAX_BOARDS }))
    return
  }
  draft.value = addBoard(draft.value, t('workbench.board.newName'))
}

function onRemoveBoard(id: string) {
  draft.value = removeBoard(draft.value, id)
}

function onAddCard() {
  if (!current.value || !picked.value) return
  if (current.value.cards.length >= MAX_CARDS) {
    ElMessage.warning(t('workbench.board.limitCards', { max: MAX_CARDS }))
    return
  }
  const def = datasetMap.value[picked.value]
  if (!def) return
  draft.value = addCard(draft.value, current.value.id, { dataset: def.key, span: def.span })
  picked.value = ''
}

function close() {
  emit('update:modelValue', false)
}

function confirm() {
  emit('save', JSON.parse(JSON.stringify(draft.value)) as BoardsState)
  close()
}
</script>

<template>
  <el-dialog
    :model-value="modelValue"
    :title="t('workbench.board.editorTitle')"
    width="var(--bs-layout-dialog-lg)"
    @update:model-value="close"
  >
    <div class="be-layout">
      <!-- 看板列表 -->
      <aside class="be-side">
        <div class="be-side-title">{{ t('workbench.board.boards') }}</div>
        <button
          v-for="board in draft.boards"
          :key="board.id"
          type="button"
          class="be-board"
          :class="{ active: board.id === draft.active }"
          @click="draft = setActiveBoard(draft, board.id)"
        >
          {{ boardTitle(board, t('workbench.board.defaultName')) }}
          <span class="be-count">{{ board.cards.length }}</span>
        </button>
        <el-button class="be-add" size="small" @click="onAddBoard">{{ t('workbench.board.new') }}</el-button>
      </aside>

      <!-- 当前看板 -->
      <section v-if="current" class="be-main">
        <div class="be-head">
          <el-input
            :model-value="current.name"
            :placeholder="t('workbench.board.defaultName')"
            maxlength="20"
            class="be-name"
            @update:model-value="(v: string) => (draft = renameBoard(draft, current!.id, v))"
          />
          <el-button
            v-if="draft.boards.length > 1"
            type="danger"
            plain
            size="small"
            @click="onRemoveBoard(current.id)"
          >
            {{ t('workbench.board.delete') }}
          </el-button>
        </div>

        <el-table :data="current.cards" size="small" border class="be-table">
          <el-table-column :label="t('workbench.board.dataset')" min-width="180">
            <template #default="{ row }">{{ labelOf(row.dataset) }}</template>
          </el-table-column>
          <el-table-column :label="t('workbench.board.span')" width="130">
            <template #default="{ row, $index }">
              <el-select
                :model-value="row.span"
                size="small"
                @update:model-value="(v: Span) => (draft = setCardSpan(draft, current!.id, $index, v))"
              >
                <el-option v-for="s in SPANS" :key="s.value" :label="t(s.labelKey)" :value="s.value" />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column :label="t('common.action.operate')" width="170">
            <template #default="{ $index }">
              <el-button
                link
                type="primary"
                :disabled="$index === 0"
                @click="draft = moveCard(draft, current!.id, $index, $index - 1)"
              >
                {{ t('workbench.board.moveUp') }}
              </el-button>
              <el-button
                link
                type="primary"
                :disabled="$index === current!.cards.length - 1"
                @click="draft = moveCard(draft, current!.id, $index, $index + 1)"
              >
                {{ t('workbench.board.moveDown') }}
              </el-button>
              <el-button link type="danger" @click="draft = removeCard(draft, current!.id, $index)">
                {{ t('common.action.delete') }}
              </el-button>
            </template>
          </el-table-column>
        </el-table>

        <div class="be-add-row">
          <el-select v-model="picked" class="be-pick" :placeholder="t('workbench.board.pickDataset')">
            <el-option v-for="d in available" :key="d.key" :label="t(d.labelKey)" :value="d.key" />
          </el-select>
          <el-button type="primary" :disabled="!picked" @click="onAddCard">{{ t('workbench.board.addCard') }}</el-button>
        </div>
      </section>
    </div>

    <template #footer>
      <el-button @click="close">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="confirm">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.be-layout {
  display: grid;
  grid-template-columns: 180px 1fr;
  gap: var(--bs-space-4);
  min-height: 320px;
}

@media (max-width: 767px) {
  .be-layout {
    grid-template-columns: 1fr;
  }
}

.be-side {
  display: flex;
  flex-direction: column;
  gap: 4px;
  border-right: 1px solid var(--bs-color-border-subtle);
  padding-right: var(--bs-space-3);
}

.be-side-title {
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
  color: var(--bs-color-fg-muted);
}

.be-board {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
  padding: var(--bs-space-2);
  border: none;
  border-radius: var(--bs-radius-sm);
  background: transparent;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
  text-align: left;
}

.be-board:hover {
  background: var(--bs-color-fill-hover);
}

.be-board.active {
  background: var(--bs-color-brand-primary-soft);
  color: var(--bs-color-primary);
}

.be-count {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.be-add {
  margin-top: var(--bs-space-2);
}

.be-head {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
}

.be-name {
  max-width: 260px;
}

.be-table {
  margin-bottom: var(--bs-space-3);
}

.be-add-row {
  display: flex;
  gap: var(--bs-space-2);
}

.be-pick {
  flex: 1;
  max-width: 320px;
}
</style>
