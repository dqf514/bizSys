/**
 * 货运登记的「最近几单」（0.87.0）—— 与 `recentTokens.ts` 同套路：
 * 令牌是 bearer 凭证，只落本机、不上报、不写日志；读写一律 try/catch。
 */

const KEY = 'bs.freightTokens'
const MAX = 5

export interface RecentFreight {
  freightNo: string
  token: string
}

function read(): RecentFreight[] {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as unknown
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter(
        (x): x is RecentFreight =>
          !!x && typeof (x as RecentFreight).freightNo === 'string' && typeof (x as RecentFreight).token === 'string',
      )
      .filter((x) => x.freightNo && x.token)
  } catch {
    return []
  }
}

function write(list: RecentFreight[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(list.slice(0, MAX)))
  } catch {
    /* 存不了就算了：发货人仍可凭「单号 + 手机号」重新查 */
  }
}

export function loadRecentFreights(): RecentFreight[] {
  return read()
}

export function rememberFreight(item: RecentFreight) {
  if (!item.freightNo || !item.token) return
  const rest = read().filter((x) => x.freightNo !== item.freightNo)
  write([item, ...rest])
}
