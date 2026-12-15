import { describe, expect, it } from 'vitest'
import {
  DEFAULT_BOARD_ID,
  MAX_BOARDS,
  MAX_CARDS,
  PREF_INDEX_KEY,
  addBoard,
  addCard,
  boardPrefKey,
  boardTitle,
  moveCard,
  parseBoards,
  removeBoard,
  removeCard,
  renameBoard,
  serializeBoards,
  setActiveBoard,
  setCardSpan,
  type BoardCard,
} from './boards'

const FALLBACK: BoardCard[] = [
  { dataset: 'myWork', span: 4 },
  { dataset: 'navAtlas', span: 8 },
]

describe('boards parse / serialize', () => {
  it('falls back to the default board when there is no pref', () => {
    const state = parseBoards(undefined, FALLBACK)
    expect(state.boards).toHaveLength(1)
    expect(state.boards[0]?.id).toBe(DEFAULT_BOARD_ID)
    expect(state.boards[0]?.cards).toEqual(FALLBACK)
    expect(state.active).toBe(DEFAULT_BOARD_ID)
  })

  it('round-trips through serialize / parse', () => {
    let state = parseBoards(undefined, FALLBACK)
    state = addBoard(state, 'Ops board')
    state = addCard(state, state.active, { dataset: 'opsOverdue', span: 6 })
    const prefs = serializeBoards(state)
    expect(prefs[PREF_INDEX_KEY]).toBeTruthy()
    // 后端约束：键 <= 32、值 <= 1024
    expect(Object.keys(prefs).every((k) => k.length <= 32)).toBe(true)
    expect(Object.values(prefs).every((v) => v.length <= 1024)).toBe(true)

    const back = parseBoards(prefs, FALLBACK)
    expect(back.boards.map((b) => b.name)).toEqual(['', 'Ops board'])
    expect(back.boards[1]?.cards).toEqual([{ dataset: 'opsOverdue', span: 6 }])
    expect(back.active).toBe(state.active)
  })

  it('migrates the legacy prefs.dashboard keeping the user order', () => {
    const prefs = {
      dashboard: JSON.stringify({
        widgets: [
          { key: 'stats', visible: true },
          { key: 'myWork', visible: false },
          { key: 'navAtlas', visible: true },
        ],
      }),
    }
    const state = parseBoards(prefs, [
      { dataset: 'myWork', span: 4 },
      { dataset: 'navAtlas', span: 8 },
      { dataset: 'stats', span: 12 },
    ])
    expect(state.boards[0]?.cards).toEqual([
      { dataset: 'stats', span: 12 },
      { dataset: 'navAtlas', span: 8 },
    ])
  })

  it('never throws on a broken index or missing board', () => {
    expect(parseBoards({ [PREF_INDEX_KEY]: '{bad json' }, FALLBACK).boards).toHaveLength(1)
    expect(parseBoards({ [PREF_INDEX_KEY]: JSON.stringify({ a: 'b9', b: ['b9'] }) }, FALLBACK).boards).toHaveLength(1)
  })

  it('normalizes an illegal span to 6', () => {
    const prefs = {
      [PREF_INDEX_KEY]: JSON.stringify({ a: 'b1', b: ['b1'] }),
      [boardPrefKey('b1')]: JSON.stringify({ n: 'x', c: [['myWork', 99], ['navAtlas', 8]] }),
    }
    const state = parseBoards(prefs, FALLBACK)
    expect(state.boards[0]?.cards[0]?.span).toBe(6)
  })
})

describe('board and card operations', () => {
  it('adds / renames / removes / switches boards', () => {
    let state = parseBoards(undefined, FALLBACK)
    state = addBoard(state, '  My board  ')
    const id = state.active
    expect(state.boards).toHaveLength(2)
    expect(boardTitle(state.boards[1]!, 'Default')).toBe('My board')

    state = renameBoard(state, id, 'Renamed')
    expect(boardTitle(state.boards[1]!, 'Default')).toBe('Renamed')

    state = setActiveBoard(state, DEFAULT_BOARD_ID)
    expect(state.active).toBe(DEFAULT_BOARD_ID)

    state = removeBoard(state, id)
    expect(state.boards).toHaveLength(1)
    expect(state.active).toBe(DEFAULT_BOARD_ID)
  })

  it('keeps at least one board and caps the board count', () => {
    const state = parseBoards(undefined, FALLBACK)
    expect(removeBoard(state, DEFAULT_BOARD_ID).boards).toHaveLength(1)

    let many = state
    for (let i = 0; i < MAX_BOARDS + 3; i += 1) many = addBoard(many, `b${i}`)
    expect(many.boards.length).toBeLessThanOrEqual(MAX_BOARDS)
  })

  it('dedupes, caps, removes, reorders and resizes cards', () => {
    let state = parseBoards(undefined, FALLBACK)
    const id = DEFAULT_BOARD_ID
    state = addCard(state, id, { dataset: 'stats', span: 12 })
    state = addCard(state, id, { dataset: 'stats', span: 6 })
    expect(state.boards[0]?.cards.filter((c) => c.dataset === 'stats')).toHaveLength(1)

    state = moveCard(state, id, 2, 0)
    expect(state.boards[0]?.cards[0]?.dataset).toBe('stats')

    state = setCardSpan(state, id, 0, 8)
    expect(state.boards[0]?.cards[0]?.span).toBe(8)

    state = removeCard(state, id, 0)
    expect(state.boards[0]?.cards.some((c) => c.dataset === 'stats')).toBe(false)

    let big = state
    for (let i = 0; i < MAX_CARDS + 5; i += 1) big = addCard(big, id, { dataset: `d${i}`, span: 6 })
    expect(big.boards[0]!.cards.length).toBeLessThanOrEqual(MAX_CARDS)
  })

  it('out-of-range moves are no-ops', () => {
    const state = parseBoards(undefined, FALLBACK)
    expect(moveCard(state, DEFAULT_BOARD_ID, 0, 9)).toEqual(state)
    expect(moveCard(state, DEFAULT_BOARD_ID, -1, 0)).toEqual(state)
  })
})
