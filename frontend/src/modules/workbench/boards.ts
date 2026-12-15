/**
 * 工作台自定义看板的**数据模型与序列化**（0.52.0，纯逻辑，可单测）。
 *
 * 存哪里：用户偏好 `sys_user_pref`（不建表）——
 * - `dash.index`：`{"a":"b1","b":["b1","b2"]}`（当前看板 + 看板顺序）
 * - `dash.<id>`：`{"n":"名称","c":[["数据集 key", 宽度], …]}`
 *
 * 为什么拆成两个键：后端 `sys_user_pref.pref_value` 是 `VARCHAR(1024)`，
 * 一个键装不下「多看板 × 多卡片」；**每个看板一个键**后单值只有几百字符。
 *
 * 兼容：老用户没有 `dash.index` 时，从 `prefs.dashboard`（`{widgets:[{key,visible}]}`）
 * 迁出默认看板，**不丢用户已经排好的顺序**。
 */

export type Span = 4 | 6 | 8 | 12

export interface BoardCard {
  dataset: string
  span: Span
}

export interface Board {
  id: string
  /** 空串 = 默认名称（由界面按 i18n 显示） */
  name: string
  cards: BoardCard[]
}

export interface BoardsState {
  active: string
  boards: Board[]
}

export const MAX_BOARDS = 6
export const MAX_CARDS = 12
export const MAX_BOARD_NAME = 20
export const PREF_INDEX_KEY = 'dash.index'
export const boardPrefKey = (id: string): string => `dash.${id}`
export const DEFAULT_BOARD_ID = 'b1'

const SPANS: Span[] = [4, 6, 8, 12]

function isSpan(v: unknown): v is Span {
  return typeof v === 'number' && SPANS.includes(v as Span)
}

function parseBoard(id: string, raw: unknown): Board | null {
  if (typeof raw !== 'string') return null
  try {
    const data = JSON.parse(raw) as { n?: unknown; c?: unknown }
    const cards: BoardCard[] = []
    if (Array.isArray(data.c)) {
      for (const item of data.c) {
        if (!Array.isArray(item) || typeof item[0] !== 'string' || !item[0]) continue
        cards.push({ dataset: item[0], span: isSpan(item[1]) ? item[1] : 6 })
      }
    }
    return {
      id,
      name: typeof data.n === 'string' ? data.n.slice(0, MAX_BOARD_NAME) : '',
      cards: cards.slice(0, MAX_CARDS),
    }
  } catch {
    return null
  }
}

/** 读用户偏好 → 看板状态；没有就回落默认看板（`fallbackCards` 由调用方按数据集默认宽度给出） */
export function parseBoards(
  prefs: Record<string, unknown> | undefined,
  fallbackCards: BoardCard[],
): BoardsState {
  const indexRaw = prefs?.[PREF_INDEX_KEY]
  if (typeof indexRaw === 'string') {
    try {
      const index = JSON.parse(indexRaw) as { a?: unknown; b?: unknown }
      const ids = Array.isArray(index.b) ? index.b.filter((x): x is string => typeof x === 'string') : []
      const boards: Board[] = []
      for (const id of ids.slice(0, MAX_BOARDS)) {
        const board = parseBoard(id, prefs?.[boardPrefKey(id)])
        if (board) boards.push(board)
      }
      if (boards.length) {
        const active = typeof index.a === 'string' && boards.some((b) => b.id === index.a) ? index.a : boards[0]!.id
        return { active, boards }
      }
    } catch {
      /* 索引坏了就回落默认看板 */
    }
  }

  // 老格式迁移：`prefs.dashboard` = { widgets: [{ key, visible }] }
  const legacy = prefs?.dashboard
  if (typeof legacy === 'string') {
    try {
      const parsed = JSON.parse(legacy) as { widgets?: Array<{ key?: unknown; visible?: unknown }> }
      const keys = (parsed.widgets ?? [])
        .filter((w) => w && typeof w.key === 'string' && w.visible !== false)
        .map((w) => String(w.key))
      const spanOf = new Map(fallbackCards.map((c) => [c.dataset, c.span]))
      const cards = keys
        .filter((k) => spanOf.has(k))
        .slice(0, MAX_CARDS)
        .map((k) => ({ dataset: k, span: spanOf.get(k) as Span }))
      if (cards.length) {
        return { active: DEFAULT_BOARD_ID, boards: [{ id: DEFAULT_BOARD_ID, name: '', cards }] }
      }
    } catch {
      /* 老格式坏了也回落默认 */
    }
  }

  return { active: DEFAULT_BOARD_ID, boards: [{ id: DEFAULT_BOARD_ID, name: '', cards: fallbackCards.slice(0, MAX_CARDS) }] }
}

/** 看板状态 → 要写回后端的偏好键值（每个看板一个键） */
export function serializeBoards(state: BoardsState): Record<string, string> {
  const out: Record<string, string> = {
    [PREF_INDEX_KEY]: JSON.stringify({ a: state.active, b: state.boards.map((b) => b.id) }),
  }
  for (const board of state.boards) {
    out[boardPrefKey(board.id)] = JSON.stringify({
      n: board.name,
      c: board.cards.map((c) => [c.dataset, c.span]),
    })
  }
  return out
}

/* ---------------- 纯操作（都返回新对象，不改入参） ---------------- */

export function nextBoardId(state: BoardsState): string {
  const used = new Set(state.boards.map((b) => b.id))
  let n = 1
  while (used.has(`b${n}`)) n += 1
  return `b${n}`
}

export function addBoard(state: BoardsState, name: string): BoardsState {
  if (state.boards.length >= MAX_BOARDS) return state
  const id = nextBoardId(state)
  return {
    active: id,
    boards: [...state.boards, { id, name: name.trim().slice(0, MAX_BOARD_NAME), cards: [] }],
  }
}

export function removeBoard(state: BoardsState, id: string): BoardsState {
  if (state.boards.length <= 1) return state
  const boards = state.boards.filter((b) => b.id !== id)
  return { active: state.active === id ? boards[0]!.id : state.active, boards }
}

export function renameBoard(state: BoardsState, id: string, name: string): BoardsState {
  return {
    ...state,
    boards: state.boards.map((b) => (b.id === id ? { ...b, name: name.trim().slice(0, MAX_BOARD_NAME) } : b)),
  }
}

export function setActiveBoard(state: BoardsState, id: string): BoardsState {
  return state.boards.some((b) => b.id === id) ? { ...state, active: id } : state
}

function mapBoard(state: BoardsState, id: string, fn: (board: Board) => Board): BoardsState {
  return { ...state, boards: state.boards.map((b) => (b.id === id ? fn(b) : b)) }
}

export function addCard(state: BoardsState, id: string, card: BoardCard): BoardsState {
  return mapBoard(state, id, (board) => {
    if (board.cards.length >= MAX_CARDS) return board
    if (board.cards.some((c) => c.dataset === card.dataset)) return board
    return { ...board, cards: [...board.cards, { dataset: card.dataset, span: card.span }] }
  })
}

export function removeCard(state: BoardsState, id: string, index: number): BoardsState {
  return mapBoard(state, id, (board) => ({ ...board, cards: board.cards.filter((_, i) => i !== index) }))
}

export function moveCard(state: BoardsState, id: string, from: number, to: number): BoardsState {
  return mapBoard(state, id, (board) => {
    if (from < 0 || to < 0 || from >= board.cards.length || to >= board.cards.length || from === to) return board
    const cards = [...board.cards]
    const [item] = cards.splice(from, 1)
    if (!item) return board
    cards.splice(to, 0, item)
    return { ...board, cards }
  })
}

export function setCardSpan(state: BoardsState, id: string, index: number, span: Span): BoardsState {
  return mapBoard(state, id, (board) => ({
    ...board,
    cards: board.cards.map((c, i) => (i === index ? { ...c, span } : c)),
  }))
}

/** 看板名（空 = 默认名由界面翻译） */
export function boardTitle(board: Board, defaultName: string): string {
  return board.name.trim() || defaultName
}
