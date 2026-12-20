/**
 * 货运车辆登记（对外免登录，0.87.0）接口客户端。
 *
 * 全部走 `publicHttp`（不带 token、401 不跳登录），与 `visitPublic.ts` 同口径 ——
 * 公开页可能被员工在同一浏览器打开，内部 token 的 401 refresh 会冲掉正在填的表单。
 */

import { publicRequest } from './publicHttp'
import type { PublicFreight, PublicFreightInput } from './types'

/** 发货人提交登记（限流：IP 5 + 手机号 3 / 10 分钟） */
export function publicRegisterFreight(data: PublicFreightInput) {
  return publicRequest<{ freightNo: string; token: string; status: string }>({
    url: '/public/freight/register',
    method: 'post',
    data,
  })
}

/** 凭「货运单号 + 手机号」换令牌（未命中与不符一律 98015，防枚举） */
export function publicLookupFreight(freightNo: string, phone: string) {
  return publicRequest<{ freightNo: string; token: string }>({
    url: '/public/freight/lookup',
    method: 'post',
    data: { freightNo, phone },
  })
}

export function publicMyFreight(token: string) {
  return publicRequest<PublicFreight>({ url: '/public/freight/my', method: 'get', params: { token } })
}

export function publicCancelFreight(token: string, remark = '') {
  return publicRequest<{ status: string; statusText: string }>({
    url: '/public/freight/cancel',
    method: 'post',
    params: { token },
    data: { remark },
  })
}
