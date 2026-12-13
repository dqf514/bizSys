import { beforeAll, describe, expect, it } from 'vitest'
import i18n, { loadLocaleMessages, setLocale, setupI18n } from './i18n'

/** t() 找不到键时会原样返回 key —— 以此判定译文是否真实挂载 */
function resolved(key: string): string {
  return i18n.global.t(key)
}

beforeAll(async () => {
  // 语言包现在按 locale 懒加载，测试里先把两种语言都塞进去
  await setupI18n()
  i18n.global.setLocaleMessage('en-US', await loadLocaleMessages('en-US'))
})

describe('i18n messages wired by namespace', () => {
  it('resolves common.* keys (regression: common was spread to root)', () => {
    for (const key of ['common.action.search', 'common.action.reset', 'common.form.createTime', 'common.app.short']) {
      expect(resolved(key), key).not.toBe(key)
    }
  })

  it('resolves every domain namespace', () => {
    const samples = [
      'menu.workbench',
      'menu.customer',
      'auth.user.logoutConfirm',
      'workbench.title',
      'admin.audit.title',
      'approval.approval.timeline',
      'crm.customer.create',
      'contract.contract.detail',
      'task.task.outConfirm',
      'finance.settlement.title',
      'knowledge.doc.title',
      'knowledge.link.title',
      'knowledge.share.title',
      'admin.recycle.retentionDays',
      'digitalasset.assetFile.title',
      'digitalasset.toolpath.action.release',
      'mes.workOrder.field.first_piece_result',
      'mes.changeRequest.option.scope.bom',
      'quality.inspection.title',
      'quality.doc.submitTip',
      'quality.capa.panel8d',
      'quality.ncr.option.disposition.concession',
      'asset.maintOrder.action.delay',
      'asset.calibration.hint.overdue',
      'asset.fixture.hint.unlimited',
      'asset.softwareLicense.hint.renew_due',
      'ehs.env.option.zone_level.green',
      'ehs.chemical.hint.low',
      'ehs.destroy.submitTip',
      'integration.link.status.disabled',
      'integration.job.stubConfirm',
      'project.shipment.status.signed',
      'modelcenter.bi.title',
      'modelcenter.cost.recalcConfirm',
      'modelcenter.lifecycle.gatesBlocked',
      'modelcenter.quality.kpi.title',
      'modelcenter.resource.energy.title',
      'modelcenter.qc.scan.action',
      'modelcenter.qc.severity.critical',
    ]
    for (const key of samples) {
      expect(resolved(key), `${key} => ${resolved(key)}`).not.toBe(key)
    }
  })

  it('switches locale to en-US and back', async () => {
    await setLocale('en-US')
    expect(i18n.global.locale.value).toBe('en-US')
    expect(resolved('common.action.search')).not.toBe('common.action.search')
    await setLocale('zh-CN')
    expect(i18n.global.locale.value).toBe('zh-CN')
  })

  it('resolves batch-G keys (nav customize + oa search)', async () => {
    for (const key of [
      'common.nav.customize',
      'oa.my.searchQ',
      'oa.my.placeholderQ',
      'approval.approval.bizTypeAll',
    ]) {
      expect(resolved(key), key).not.toBe(key)
    }
    await setLocale('en-US')
    for (const key of ['common.nav.customize', 'oa.my.searchQ', 'approval.approval.bizTypeAll']) {
      expect(resolved(key), key).not.toBe(key)
    }
    await setLocale('zh-CN')
  })

  it('lazy loading keeps every namespace under its own filename-derived key', async () => {
    const zh = await loadLocaleMessages('zh-CN')
    const en = await loadLocaleMessages('en-US')
    expect(Object.keys(zh).sort()).toEqual(Object.keys(en).sort())
    // 命名空间来自文件名，33 个域一个不少（新增域时同步这里）
    expect(Object.keys(zh)).toHaveLength(33)
    expect(zh.common).toBeTypeOf('object')
    expect(zh.menu).toBeTypeOf('object')
  })
})
