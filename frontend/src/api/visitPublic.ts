/**
 * 访客自助预约（对外免登录）接口客户端。
 *
 * 全部走 `publicHttp`（不带 token、401 不跳登录）。**不要**改用 `http.ts` ——
 * 公开页被员工在同一个浏览器里打开时，内部 token 会在 401 时触发 refresh 并把
 * 访客正在填的表单冲掉。
 */

import { publicBlob, publicRequest } from './publicHttp'
import type { Branding } from './settings'
import type {
  PublicVisit,
  PublicVisitApplyInput,
  PublicVisitApplyResult,
  PublicVisitInviteInfo,
  PublicVisitLookupResult,
  PublicVisitPass,
  PublicVisitZone,
} from './types'

/** 品牌信息（站点名 / Logo）—— 公开页用自己的实例取，不借内部 `request` */
export function getPublicBranding() {
  return publicRequest<Branding>({ url: '/public/branding', method: 'get' })
}

/** 往来单位联想 —— 只回名称；<2 字符后端直接返回空 */
export function publicCompanySuggest(q: string) {
  return publicRequest<{ items: { name: string }[] }>({
    url: '/public/visit/companies',
    method: 'get',
    params: { q },
  })
}

export function publicZoneOptions() {
  return publicRequest<{ items: PublicVisitZone[] }>({ url: '/public/visit/zones', method: 'get' })
}

export function publicInviteInfo(token: string) {
  return publicRequest<PublicVisitInviteInfo>({
    url: '/public/visit/invite',
    method: 'get',
    params: { token },
  })
}

export function publicApplyVisit(data: PublicVisitApplyInput) {
  return publicRequest<PublicVisitApplyResult>({ url: '/public/visit/apply', method: 'post', data })
}

/** 凭「单号 + 手机号」换查询令牌（未命中与手机号不符是同一个错误，防单号枚举） */
export function publicLookupVisit(visitNo: string, phone: string) {
  return publicRequest<PublicVisitLookupResult>({
    url: '/public/visit/lookup',
    method: 'post',
    data: { visitNo, phone },
  })
}

export function publicMyVisit(token: string) {
  return publicRequest<PublicVisit>({ url: '/public/visit/my', method: 'get', params: { token } })
}

export function publicCancelVisit(token: string, remark = '') {
  return publicRequest<{ status: string; statusText: string }>({
    url: '/public/visit/cancel',
    method: 'post',
    params: { token },
    data: { remark },
  })
}

/** 通行凭证二维码（SVG）—— 由调用方 `URL.createObjectURL` 展示 */
export function publicVisitQr(token: string) {
  return publicBlob('/public/visit/qr', { token })
}

/** 公开通行证页数据（凭证码即持有凭证，兼容已发出的旧二维码） */
export function publicVisitPass(visitId: number, code: string) {
  return publicRequest<PublicVisitPass>({
    url: `/portal/visits/${visitId}/pass`,
    method: 'get',
    params: { code },
  })
}
