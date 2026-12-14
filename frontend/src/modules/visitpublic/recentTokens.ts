/**
 * 访客自助预约的「最近几张单」（0.44.0）。
 *
 * 微信里关掉页面再回来时，访客手里往往只有截图 —— 把 `visitNo + 查询令牌` 记在
 * 本机 `localStorage`，首页就能直接给出入口，不必再翻聊天记录找单号。
 *
 * **令牌是 bearer 凭证**：只落本机、不上报、不写日志；公共设备上访客可自行清空
 * （`clearRecentVisits`）。读写一律 try/catch —— 隐私模式下 `localStorage` 会抛异常，
 * 记不住不影响主流程。
 */

const KEY = 'bs.visitTokens'
const MAX = 5

export interface RecentVisit {
  visitNo: string
  token: string
}

function read(): RecentVisit[] {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as unknown
    if (!Array.isArray(parsed)) return []
    return parsed
      .filter(
        (x): x is RecentVisit =>
          !!x && typeof (x as RecentVisit).visitNo === 'string' && typeof (x as RecentVisit).token === 'string',
      )
      .filter((x) => x.visitNo && x.token)
  } catch {
    return []
  }
}

function write(list: RecentVisit[]) {
  try {
    localStorage.setItem(KEY, JSON.stringify(list.slice(0, MAX)))
  } catch {
    /* 存不了就算了：访客仍可凭「单号 + 手机号」重新查 */
  }
}

export function loadRecentVisits(): RecentVisit[] {
  return read()
}

/** 记一张单（按单号去重，最新的排最前，最多 MAX 张） */
export function rememberVisit(item: RecentVisit) {
  if (!item.visitNo || !item.token) return
  const rest = read().filter((x) => x.visitNo !== item.visitNo)
  write([item, ...rest])
}

export function clearRecentVisits() {
  try {
    localStorage.removeItem(KEY)
  } catch {
    /* ignore */
  }
}
