import assert from 'node:assert/strict'
import fs from 'node:fs'
import http from 'node:http'
import os from 'node:os'
import path from 'node:path'
import { after, before, describe, it } from 'node:test'

import { DEFAULT_SERVER_URL, normalizeServerUrl, partitionForServer, parseStoredConfig } from '../dist-test/config.cjs'
import { startLoopbackServer } from '../dist-test/loopback.cjs'

describe('config helpers', () => {
  it('uses https://portal.hmvic.cn as built-in default server URL', () => {
    assert.equal(DEFAULT_SERVER_URL, 'https://portal.hmvic.cn')
  })
  it('normalizes bare hosts, trailing slashes and pasted /api paths', () => {
    assert.equal(normalizeServerUrl('192.168.1.10:18080'), 'http://192.168.1.10:18080')
    assert.equal(normalizeServerUrl('http://example.com:8080/'), 'http://example.com:8080')
    assert.equal(normalizeServerUrl('http://example.com:8080/api/v1/'), 'http://example.com:8080')
    assert.equal(normalizeServerUrl(' https://lims.example.cn/api '), 'https://lims.example.cn')
    assert.equal(normalizeServerUrl('http://host/sub/api/v1'), 'http://host/sub')
  })

  it('rejects non-http schemes, embedded credentials and empty input', () => {
    assert.throws(() => normalizeServerUrl(''))
    assert.throws(() => normalizeServerUrl('file:///etc/passwd'))
    assert.throws(() => normalizeServerUrl('javascript:alert(1)'))
    assert.throws(() => normalizeServerUrl('ftp://example.com'))
    assert.throws(() => normalizeServerUrl('http://user:pw@example.com'))
  })

  it('partitions per server deterministically and parses stored config safely', () => {
    assert.equal(partitionForServer('http://a:1'), partitionForServer('http://a:1'))
    assert.notEqual(partitionForServer('http://a:1'), partitionForServer('http://b:2'))
    assert.deepEqual(parseStoredConfig('{"serverUrl":"http://x"}'), { serverUrl: 'http://x' })
    assert.deepEqual(parseStoredConfig('broken'), {})
  })
})

describe('loopback static server and /api proxy', () => {
  let tmpDir
  let upstream
  let upstreamUrl
  let loop
  let currentServer = ''
  const saved = []

  before(async () => {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'bizsys-desktop-test-'))
    fs.mkdirSync(path.join(tmpDir, 'assets'), { recursive: true })
    fs.writeFileSync(path.join(tmpDir, 'index.html'), '<html><body>SPA_SHELL_OK</body></html>')
    fs.writeFileSync(path.join(tmpDir, 'assets', 'app.js'), 'console.log("ok");')
    fs.writeFileSync(path.join(tmpDir, 'secret-outside.txt'), 'SHOULD_NEVER_BE_SERVED')

    upstream = http.createServer((req, res) => {
      if (req.url.startsWith('/api/v1/health')) {
        res.writeHead(200, { 'Content-Type': 'application/json' })
        res.end(JSON.stringify({ code: 0, data: { status: 'up' } }))
        return
      }
      if (req.url.startsWith('/api/v1/bin')) {
        res.writeHead(200, {
          'Content-Type': 'application/octet-stream',
          'Content-Disposition': 'attachment; filename="a.xlsx"',
        })
        res.end(Buffer.from([0, 1, 2, 255, 128, 10]))
        return
      }
      const chunks = []
      req.on('data', (c) => chunks.push(c))
      req.on('end', () => {
        res.writeHead(201, { 'Content-Type': 'application/json', 'X-Upstream': 'yes' })
        res.end(
          JSON.stringify({
            url: req.url,
            method: req.method,
            auth: req.headers.authorization || '',
            body: Buffer.concat(chunks).toString('utf-8'),
          }),
        )
      })
    })
    await new Promise((r) => upstream.listen(0, '127.0.0.1', r))
    upstreamUrl = `http://127.0.0.1:${upstream.address().port}`

    loop = await startLoopbackServer({
      staticDir: tmpDir,
      getServerUrl: () => currentServer,
      getAppVersion: () => '9.9.9-test',
      onSaveServerUrl: (url) => {
        currentServer = url
        saved.push(url)
      },
    })
  })

  after(async () => {
    await loop?.close()
    await new Promise((r) => upstream?.close(r))
    fs.rmSync(tmpDir, { recursive: true, force: true })
  })

  it('serves index.html with CSP and SPA history fallback, and real asset 404', async () => {
    const home = await fetch(`${loop.origin}/`)
    assert.equal(home.status, 200)
    assert.match(home.headers.get('content-security-policy') || '', /default-src 'self'/)
    assert.match(await home.text(), /SPA_SHELL_OK/)

    const deep = await fetch(`${loop.origin}/contract/contracts`)
    assert.match(await deep.text(), /SPA_SHELL_OK/)

    const js = await fetch(`${loop.origin}/assets/app.js`)
    assert.equal(js.status, 200)
    assert.match(js.headers.get('content-type') || '', /javascript/)

    const missingJs = await fetch(`${loop.origin}/assets/missing.js`)
    assert.equal(missingJs.status, 404)
  })

  it('blocks path traversal outside static root', async () => {
    const r = await fetch(`${loop.origin}/..%2fsecret-outside.txt`)
    assert.notEqual(r.status, 200)
  })

  it('returns 503 for /api when no server configured, then proxies with headers/body preserved', async () => {
    currentServer = ''
    const empty = await fetch(`${loop.origin}/api/v1/anything`)
    assert.equal(empty.status, 503)

    currentServer = upstreamUrl
    const get = await fetch(`${loop.origin}/api/v1/list?q=a&page=2`, {
      headers: { Authorization: 'Bearer tok-123' },
    })
    const gj = await get.json()
    assert.equal(get.status, 201)
    assert.equal(get.headers.get('x-upstream'), 'yes')
    assert.equal(gj.url, '/api/v1/list?q=a&page=2')
    assert.equal(gj.auth, 'Bearer tok-123')

    const post = await fetch(`${loop.origin}/api/v1/echo`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ hello: '中文与数据' }),
    })
    const pj = await post.json()
    assert.equal(pj.body, JSON.stringify({ hello: '中文与数据' }))

    const bin = await fetch(`${loop.origin}/api/v1/bin`)
    assert.equal(bin.headers.get('content-disposition'), 'attachment; filename="a.xlsx"')
    assert.deepEqual(Buffer.from(await bin.arrayBuffer()), Buffer.from([0, 1, 2, 255, 128, 10]))
  })

  it('setup config endpoint validates health before saving server URL', async () => {
    const bad = await fetch(`${loop.origin}/__desktop__/config`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ serverUrl: 'file:///tmp/x' }),
    })
    assert.equal(bad.status, 400)

    // 找一个未监听的空闲端口制造不可达场景
    const closedProbe = http.createServer()
    await new Promise((r) => closedProbe.listen(0, '127.0.0.1', r))
    const closedPort = closedProbe.address().port
    await new Promise((r) => closedProbe.close(r))
    const beforeSaved = saved.length
    const unreachable = await fetch(`${loop.origin}/__desktop__/config`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ serverUrl: `http://127.0.0.1:${closedPort}` }),
    })
    assert.equal(unreachable.status, 400)
    assert.equal(saved.length, beforeSaved, 'unreachable server must not be saved')

    const ok = await fetch(`${loop.origin}/__desktop__/config`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ serverUrl: `${upstreamUrl}/api/v1/` }),
    })
    const okBody = await ok.json()
    assert.equal(ok.status, 200)
    assert.equal(okBody.ok, true)
    assert.equal(okBody.serverUrl, upstreamUrl)
    assert.equal(saved[saved.length - 1], upstreamUrl)

    const setupHtml = await (await fetch(`${loop.origin}/__desktop__/setup`)).text()
    assert.match(setupHtml, new RegExp(upstreamUrl.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')))
  })
})


describe('setup page default server address', () => {
  it('prefills https://portal.hmvic.cn when server URL is empty', async () => {
    const s = await startLoopbackServer({
      staticDir: process.cwd(),
      getServerUrl: () => '',
      getAppVersion: () => 't',
      onSaveServerUrl: () => {},
    })
    try {
      const html = await (await fetch(`${s.origin}/__desktop__/setup`)).text()
      assert.match(html, /value="https:\/\/portal\.hmvic\.cn"/)
      assert.match(html, /id="resetBtn"/)
      assert.match(html, /id="backBtn"/)
    } finally {
      await s.close()
    }
  })
})
