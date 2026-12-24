import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import {
  buildRestartDialogOptions,
  createRestartInstaller,
  FORCE_EXIT_FALLBACK_MS,
} from '../dist-test/updateFlow.cjs'

describe('restart and install update flow', () => {
  it('dialog defaults to immediate restart with silent + auto-reopen semantics documented', () => {
    const opts = buildRestartDialogOptions('1.0.5')
    assert.equal(opts.defaultId, 0)
    assert.equal(opts.cancelId, 1)
    assert.deepEqual(opts.buttons, ['立即重启安装', '稍后'])
    assert.match(opts.message, /1\.0\.5/)
  })

  it('marks quitting, invokes quitAndInstall(true, true) once, and ignores duplicate clicks', () => {
    const calls = []
    let quitting = false
    let timerFn = null
    const inst = createRestartInstaller({
      setQuitting: (v) => { quitting = v },
      quitAndInstall: (s, f) => calls.push(['quitAndInstall', s, f]),
      destroyWindows: () => calls.push(['destroyWindows']),
      quitApp: () => calls.push(['quitApp']),
      schedule: (fn) => { timerFn = fn; return 1 },
      cancelSchedule: () => {},
    })
    assert.equal(inst.isStarted(), false)
    inst.restart()
    inst.restart()
    assert.equal(quitting, true)
    assert.deepEqual(calls, [['quitAndInstall', true, true]])
    // 未触发兜底定时前不销毁窗口
    assert.equal(timerFn !== null, true)
  })

  it('fallback timer destroys blocking windows and quits app even if quitAndInstall throws', () => {
    const calls = []
    let timerFn = null
    const inst = createRestartInstaller({
      setQuitting: () => {},
      quitAndInstall: () => { throw new Error('stub failure') },
      destroyWindows: () => calls.push('destroy'),
      quitApp: () => calls.push('quit'),
      schedule: (fn, ms) => { assert.equal(ms, FORCE_EXIT_FALLBACK_MS); timerFn = fn; return 'h' },
      cancelSchedule: () => {},
    })
    assert.doesNotThrow(() => inst.restart())
    assert.equal(calls.length, 0)
    timerFn()
    assert.deepEqual(calls, ['destroy', 'quit'])
  })

  it('dispose cancels pending fallback timer on clean exit', () => {
    let cancelled = null
    const inst = createRestartInstaller({
      setQuitting: () => {},
      quitAndInstall: () => {},
      destroyWindows: () => {},
      quitApp: () => {},
      schedule: () => 'timer-handle',
      cancelSchedule: (h) => { cancelled = h },
    })
    inst.restart()
    inst.dispose()
    assert.equal(cancelled, 'timer-handle')
  })
})
