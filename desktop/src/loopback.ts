import fs from 'node:fs'
import http from 'node:http'
import https from 'node:https'
import path from 'node:path'
import { DEFAULT_SERVER_URL, normalizeServerUrl } from './config'

const MIME: Record<string, string> = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.webmanifest': 'application/manifest+json; charset=utf-8',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.jpeg': 'image/jpeg',
  '.gif': 'image/gif',
  '.webp': 'image/webp',
  '.ico': 'image/x-icon',
  '.txt': 'text/plain; charset=utf-8',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
  '.ttf': 'font/ttf',
  '.map': 'application/json; charset=utf-8',
}

const ASSET_EXT_RE = /\.(js|mjs|css|map|json|svg|png|jpe?g|gif|webp|ico|woff2?|ttf|txt|webmanifest)$/i

/** 与 deploy/nginx.conf 保持一致的 CSP（本地回环只连自己 /api，connect-src 保持 'self'） */
const INDEX_CSP =
  "default-src 'self'; script-src 'self' 'sha256-syJq8rBiH+WYyQQ/tTBCdxBjrhpbWTu/n0RHAAvnxd0='; " +
  "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; " +
  "connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self'; form-action 'self'"

const HOP_BY_HOP = new Set([
  'connection',
  'keep-alive',
  'proxy-authenticate',
  'proxy-authorization',
  'proxy-connection',
  'te',
  'trailer',
  'transfer-encoding',
  'upgrade',
  'host',
])

const SETUP_CSP =
  "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; " +
  "img-src 'self' data:; form-action 'self'; base-uri 'none'"

function buildSetupHtml(initialUrl: string): string {
  const safeInitial = (initialUrl || DEFAULT_SERVER_URL).replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;')
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>连接服务器 - HMVIC 业务系统</title>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: "Segoe UI", "Microsoft YaHei", sans-serif; background: #f4f5f6; color: #32363a; display: flex; align-items: center; justify-content: center; min-height: 100vh; }
  .card { width: 440px; max-width: calc(100vw - 32px); background: #fff; border: 1px solid #e8eaee; border-radius: 12px; padding: 32px; box-shadow: 0 8px 28px rgba(15, 23, 42, 0.08); }
  h1 { margin: 0 0 8px; font-size: 20px; }
  p.sub { margin: 0 0 24px; color: #6a6d71; font-size: 13px; line-height: 1.6; }
  label { display: block; font-size: 13px; font-weight: 600; margin-bottom: 8px; }
  input { width: 100%; height: 40px; border: 1px solid #c2c8d0; border-radius: 6px; padding: 0 12px; font-size: 14px; }
  input:focus { outline: 2px solid rgba(10, 108, 209, 0.2); border-color: #0a6ed1; }
  .hint { margin-top: 8px; font-size: 12px; color: #6a6d71; line-height: 1.6; }
  button { margin-top: 20px; width: 100%; height: 40px; border: 0; border-radius: 6px; background: #0a6ed1; color: #fff; font-size: 14px; font-weight: 600; cursor: pointer; }
  button:disabled { opacity: 0.6; cursor: not-allowed; }
  .msg { margin-top: 14px; font-size: 13px; min-height: 20px; }
  .msg.ok { color: #16803a; }
  .msg.err { color: #d4380d; }
</style>
</head>
<body>
  <div class="card">
    <form id="f">
      <h1>服务器设置</h1>
      <p class="sub">默认连接公司正式服务器。如需切换内网测试环境或其他地址，可在此修改。</p>
      <label for="url">服务器地址</label>
      <input id="url" name="url" value="${safeInitial}" placeholder="${DEFAULT_SERVER_URL}" autocomplete="off">
      <div class="hint">默认地址：${DEFAULT_SERVER_URL}。支持 IP 或域名（自动补协议），末尾的 /api 会自动忽略。</div>
      <button type="submit" id="btn">保存并连接</button>
    </form>
    <button type="button" id="resetBtn" style="margin-top:10px;background:#edeff1;color:#32363a">恢复默认地址</button>
    <div class="msg" id="msg"></div>
    <button type="button" id="backBtn" style="margin-top:4px;background:transparent;color:#0a6ed1;height:32px">返回系统</button>
  </div>
<script>
  const form = document.getElementById('f');
  const input = document.getElementById('url');
  const btn = document.getElementById('btn');
  const msg = document.getElementById('msg');
  const resetBtn = document.getElementById('resetBtn');
  const backBtn = document.getElementById('backBtn');
  resetBtn.addEventListener('click', () => {
    input.value = "${DEFAULT_SERVER_URL}";
    msg.className = 'msg';
    msg.textContent = '';
    input.focus();
  });
  backBtn.addEventListener('click', () => {
    window.location.href = '/';
  });
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    btn.disabled = true;
    msg.className = 'msg';
    msg.textContent = '正在连接服务器…';
    try {
      const resp = await fetch('/__desktop__/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ serverUrl: input.value })
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        msg.className = 'msg err';
        msg.textContent = data.error || '连接失败，请检查地址与网络';
        btn.disabled = false;
        return;
      }
      msg.className = 'msg ok';
      msg.textContent = '连接成功，正在进入系统…';
    } catch (err) {
      msg.className = 'msg err';
      msg.textContent = '请求本地代理失败，请重试';
      btn.disabled = false;
    }
  });
</script>
</body>
</html>`
}

function sendJson(res: http.ServerResponse, status: number, obj: unknown): void {
  const body = JSON.stringify(obj)
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' })
  res.end(body)
}

function readBody(req: http.IncomingMessage, limitBytes = 16384): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = []
    let size = 0
    req.on('data', (c: Buffer) => {
      size += c.length
      if (size > limitBytes) {
        reject(new Error('请求体过大'))
        req.destroy()
        return
      }
      chunks.push(c)
    })
    req.on('end', () => resolve(Buffer.concat(chunks).toString('utf-8')))
    req.on('error', reject)
  })
}

/** 连通性自检：请求目标服务器的 /api/v1/health，期望 200 且包含 up/ok 状态 */
export function checkServerHealth(serverUrl: string, timeoutMs = 6000): Promise<void> {
  const base = normalizeServerUrl(serverUrl)
  const url = new URL(`${base}/api/v1/health`)
  const mod = url.protocol === 'https:' ? https : http
  return new Promise((resolve, reject) => {
    const req = mod.request(
      {
        protocol: url.protocol,
        hostname: url.hostname,
        port: url.port || undefined,
        path: url.pathname + url.search,
        method: 'GET',
        timeout: timeoutMs,
        headers: { Accept: 'application/json', Host: url.host },
      },
      (res) => {
        const chunks: Buffer[] = []
        res.on('data', (c: Buffer) => {
          if (Buffer.concat(chunks).length < 65536) chunks.push(c)
        })
        res.on('end', () => {
          if (res.statusCode !== 200) {
            reject(new Error(`服务器返回 HTTP ${res.statusCode}，请确认地址指向业务系统后端`))
            return
          }
          try {
            const j = JSON.parse(Buffer.concat(chunks).toString('utf-8'))
            const st = j?.data?.status ?? j?.status
            if (st === 'up' || st === 'ok' || j?.code === 0) {
              resolve()
            } else {
              reject(new Error('服务器响应不是有效的业务系统健康接口'))
            }
          } catch {
            reject(new Error('服务器响应格式不正确，请确认地址指向业务系统（而非其他网站）'))
          }
        })
      },
    )
    req.on('timeout', () => {
      req.destroy(new Error('连接服务器超时'))
    })
    req.on('error', (err) => {
      reject(new Error(`无法连接服务器：${err.message}`))
    })
    req.end()
  })
}

function proxyToServer(
  req: http.IncomingMessage,
  res: http.ServerResponse,
  serverUrl: string,
): void {
  let target: URL
  try {
    target = new URL(`${serverUrl}${req.url || '/'}`)
  } catch {
    sendJson(res, 400, { code: 10001, message: '无效请求地址', data: null })
    return
  }
  const mod = target.protocol === 'https:' ? https : http
  const headers: http.OutgoingHttpHeaders = {}
  for (const [k, v] of Object.entries(req.headers)) {
    if (HOP_BY_HOP.has(k.toLowerCase()) || v === undefined) continue
    headers[k] = v
  }
  headers.host = target.host
  headers['x-forwarded-proto'] = target.protocol.replace(':', '')

  const upstream = mod.request(
    {
      protocol: target.protocol,
      hostname: target.hostname,
      port: target.port || undefined,
      path: target.pathname + target.search,
      method: req.method || 'GET',
      headers,
      timeout: 300000,
    },
    (upRes) => {
      const resHeaders: http.OutgoingHttpHeaders = {}
      for (const [k, v] of Object.entries(upRes.headers)) {
        if (HOP_BY_HOP.has(k.toLowerCase()) || v === undefined) continue
        resHeaders[k] = v
      }
      res.writeHead(upRes.statusCode || 502, resHeaders)
      upRes.pipe(res)
    },
  )
  upstream.on('timeout', () => {
    upstream.destroy(new Error('upstream timeout'))
  })
  upstream.on('error', () => {
    if (!res.headersSent) {
      sendJson(res, 502, { code: 10005, message: '无法连接中心服务器，请检查网络或切换服务器地址', data: null })
    } else {
      res.destroy()
    }
  })
  req.pipe(upstream)
}

function serveStatic(
  req: http.IncomingMessage,
  res: http.ServerResponse,
  staticDir: string,
): void {
  let pathname: string
  try {
    pathname = decodeURIComponent(new URL(req.url || '/', 'http://127.0.0.1').pathname)
  } catch {
    res.writeHead(400)
    res.end('Bad request')
    return
  }
  if (pathname.includes('\0')) {
    res.writeHead(400)
    res.end('Bad request')
    return
  }
  const rel = pathname === '/' ? '/index.html' : pathname
  const resolved = path.resolve(staticDir, `.${rel}`)
  const rootResolved = path.resolve(staticDir)
  if (resolved !== rootResolved && !resolved.startsWith(rootResolved + path.sep)) {
    res.writeHead(403)
    res.end('Forbidden')
    return
  }

  const writeFile = (file: string) => {
    const ext = path.extname(file).toLowerCase()
    const headers: Record<string, string> = {
      'Content-Type': MIME[ext] || 'application/octet-stream',
      'Cache-Control': ext === '.html' ? 'no-cache, must-revalidate' : 'public, max-age=3600',
      'X-Content-Type-Options': 'nosniff',
    }
    if (ext === '.html') headers['Content-Security-Policy'] = INDEX_CSP
    res.writeHead(200, headers)
    if (req.method === 'HEAD') {
      res.end()
      return
    }
    fs.createReadStream(file).pipe(res)
  }

  if (fs.existsSync(resolved) && fs.statSync(resolved).isFile()) {
    writeFile(resolved)
    return
  }
  // SPA history 路由回退（与 nginx try_files $uri $uri/ /index.html 等价）；
  // 带资源扩展名但找不到文件时返回 404，绝不回退成 HTML 冒充 JS
  const indexHtml = path.join(rootResolved, 'index.html')
  if (!ASSET_EXT_RE.test(pathname) && fs.existsSync(indexHtml)) {
    writeFile(indexHtml)
    return
  }
  res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' })
  res.end('Not Found')
}

export interface LoopbackOptions {
  staticDir: string
  getServerUrl: () => string
  onSaveServerUrl: (normalizedUrl: string) => void | Promise<void>
  getAppVersion: () => string
}

export interface RunningLoopback {
  port: number
  origin: string
  close: () => Promise<void>
}

export function startLoopbackServer(options: LoopbackOptions): Promise<RunningLoopback> {
  const server = http.createServer(async (req, res) => {
    try {
      const rawPath = new URL(req.url || '/', 'http://127.0.0.1').pathname

      if (rawPath === '/__desktop__/health' && req.method === 'GET') {
        sendJson(res, 200, {
          ok: true,
          serverUrl: options.getServerUrl(),
          version: options.getAppVersion(),
        })
        return
      }

      if (rawPath === '/__desktop__/setup' && req.method === 'GET') {
        res.writeHead(200, {
          'Content-Type': 'text/html; charset=utf-8',
          'Cache-Control': 'no-store',
          'Content-Security-Policy': SETUP_CSP,
        })
        res.end(buildSetupHtml(options.getServerUrl()))
        return
      }

      if (rawPath === '/__desktop__/config' && req.method === 'POST') {
        try {
          const body = JSON.parse(await readBody(req)) as { serverUrl?: unknown }
          const normalized = normalizeServerUrl(typeof body.serverUrl === 'string' ? body.serverUrl : '')
          await checkServerHealth(normalized)
          await options.onSaveServerUrl(normalized)
          sendJson(res, 200, { ok: true, serverUrl: normalized })
        } catch (err) {
          sendJson(res, 400, { ok: false, error: err instanceof Error ? err.message : '服务器配置失败' })
        }
        return
      }

      if (rawPath === '/api' || rawPath.startsWith('/api/')) {
        const serverUrl = options.getServerUrl()
        if (!serverUrl) {
          sendJson(res, 503, { code: 10005, message: '尚未配置业务服务器地址', data: null })
          return
        }
        proxyToServer(req, res, serverUrl)
        return
      }

      if (req.method !== 'GET' && req.method !== 'HEAD') {
        res.writeHead(405)
        res.end('Method Not Allowed')
        return
      }
      serveStatic(req, res, options.staticDir)
    } catch (err) {
      if (!res.headersSent) {
        sendJson(res, 500, { code: 10005, message: '桌面本地服务内部错误', data: null })
      } else {
        res.end()
      }
    }
  })

  return new Promise((resolve, reject) => {
    server.once('error', reject)
    server.listen(0, '127.0.0.1', () => {
      const addr = server.address()
      if (!addr || typeof addr === 'string') {
        reject(new Error('本地回环服务端口分配失败'))
        return
      }
      const port = addr.port
      resolve({
        port,
        origin: `http://127.0.0.1:${port}`,
        close: () =>
          new Promise<void>((done) => {
            server.close(() => done())
            server.closeAllConnections?.()
          }),
      })
    })
  })
}
