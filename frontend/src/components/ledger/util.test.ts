import { describe, expect, it } from 'vitest'
import { statusTag, toCamel, toSnake } from './util'

describe('ledger key helpers', () => {
  it('round-trips snake_case <-> camelCase', () => {
    for (const key of ['asset_id', 'file_size_mb', 'checksum_sha256', 'first_piece_result', 'qc']) {
      expect(toSnake(toCamel(key)), key).toBe(key)
    }
  })

  it('keeps already-camel keys intact when converting to snake', () => {
    expect(toSnake('fileSizeMb')).toBe('file_size_mb')
    expect(toSnake('ncChecksum')).toBe('nc_checksum')
    // 数字不拆：列名是 `checksum_sha256`，不是 `checksum_sha_2_5_6`
    expect(toSnake('checksumSha256')).toBe('checksum_sha256')
    expect(toCamel('orderNo')).toBe('orderNo')
  })
})

describe('statusTag', () => {
  it('marks terminal-bad states as danger', () => {
    for (const s of ['void', 'rejected', 'disabled', 'shortage']) {
      expect(statusTag(s), s).toBe('danger')
    }
  })

  it('marks terminal-good states as success', () => {
    for (const s of ['done', 'confirmed', 'released', 'accepted', 'ready', 'approved']) {
      expect(statusTag(s), s).toBe('success')
    }
  })

  it('marks in-flight / frozen states as warning', () => {
    for (const s of ['frozen', 'paused', 'approving', 'in_progress', 'printing', 'baking']) {
      expect(statusTag(s), s).toBe('warning')
    }
  })

  it('falls back to info for unknown states', () => {
    expect(statusTag('draft')).toBe('info')
    expect(statusTag('ordered')).toBe('info')
    expect(statusTag('')).toBe('info')
  })
})
