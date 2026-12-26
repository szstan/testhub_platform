import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { runInNewContext } from 'node:vm'
import test from 'node:test'
import { build } from 'esbuild'
import { ref, computed } from 'vue'

const frontend = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const source = await readFile(resolve(frontend, 'src/stores/user.js'), 'utf8')
const bundle = await build({
  stdin: { contents: source, resolveDir: frontend, loader: 'js' },
  bundle: true, write: false, platform: 'node', format: 'cjs',
  plugins: [{ name: 'isolated-window-imports', setup(builder) {
    builder.onResolve({ filter: /.*/ }, args => ({ path: args.path, namespace: 'window-fixture' }))
    builder.onLoad({ filter: /.*/, namespace: 'window-fixture' }, args => ({
      contents: args.path === 'pinia' ? 'export const defineStore = (_id, setup) => setup;'
        : args.path === 'vue' ? 'export const ref = __vue.ref; export const computed = __vue.computed;'
          : args.path === '@/utils/api' ? 'export default __api;'
            : args.path === '@/utils/safe-storage' ? 'export const getSafeStorage = () => ({ removeItem() {} });'
              : 'export const track = () => {};', loader: 'js',
    }))
  } }],
})
const turn = () => new Promise(resolve => setImmediate(resolve))
const deferred = () => {
  let resolvePromise
  const promise = new Promise(resolve => { resolvePromise = resolve })
  return { promise, resolve: resolvePromise }
}
const token = (label, userId = 1) => `header.${Buffer.from(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 3600, label, user_id: userId })).toString('base64url')}.signature`

// Separate JS globals represent separate windows. Only the browser lock manager
// and cookie transport are shared. No credentials or JWT enter shared storage.
const lockManager = () => {
  let tail = Promise.resolve()
  return { request(_name, _options, callback) {
    const pending = tail.then(() => callback())
    tail = pending.catch(() => {})
    return pending
  } }
}
function windowStore(locks, post) {
  const module = { exports: {} }
  runInNewContext(bundle.outputFiles[0].text, {
    module, exports: module.exports, __vue: { ref, computed }, __api: { post },
    navigator: { locks }, localStorage: { removeItem() {} },
    window: new EventTarget(), Event, atob: globalThis.atob,
    setInterval: () => 1, clearInterval() {}, console,
  })
  const store = module.exports.useUserStore()
  store.applySession({ access: token('initial'), user: { id: 1, username: 'fixture' } })
  return store
}

test('two windows serialize cookie rotation while retaining both authenticated sessions', async () => {
  const locks = lockManager()
  const firstResponse = deferred()
  let active = 0, maximum = 0, calls = 0
  const transport = async () => {
    calls++
    const sequence = calls
    maximum = Math.max(maximum, ++active)
    if (sequence === 1) await firstResponse.promise
    active--
    return { data: { access: token(`rotation-${sequence}`) } }
  }
  const a = windowStore(locks, transport)
  const b = windowStore(locks, transport)
  const first = a.refreshAccessToken()
  const second = b.refreshAccessToken()
  await turn()
  const observedMaximum = maximum
  firstResponse.resolve()
  await Promise.all([first, second])
  assert.equal(observedMaximum, 1, 'second window must wait before sending a refresh request')
  assert.equal(maximum, 1)
  assert.equal(calls, 2)
  assert.equal(a.isAuthenticated.value && b.isAuthenticated.value, true)
})

test('a refresh after another window logs in rejects the other account token without logging it out', async () => {
  const locks = lockManager()
  const accountARequests = []
  const accountBRequests = []
  let sharedCookieAccount = 1
  const a = windowStore(locks, async url => {
    accountARequests.push(url)
    if (url === '/auth/logout/') sharedCookieAccount = null
    return { data: { access: token('refresh-for-account-b', sharedCookieAccount) } }
  })
  const b = windowStore(locks, async url => {
    accountBRequests.push(url)
    sharedCookieAccount = 2
    return { data: { access: token('login-account-b', 2), user: { id: 2, username: 'fixture-b' } } }
  })
  a.applySession({ access: token('initial-account-a'), user: { id: 1, username: 'fixture-a', is_admin: true } })

  await b.login({ username: 'synthetic-account-b', password: 'synthetic-only' })
  assert.equal(a.user.value.id, 1)
  assert.equal(a.isAdmin.value, true)
  assert.equal(b.user.value.id, 2)
  assert.equal(sharedCookieAccount, 2)

  await assert.rejects(a.refreshAccessToken(), /Refreshed access token identity mismatch/)

  assert.equal(a.isAuthenticated.value, false)
  assert.equal(a.user.value, null)
  assert.equal(a.accessToken.value, '')
  assert.equal(a.isAdmin.value, false)
  assert.equal(b.isAuthenticated.value, true)
  assert.equal(sharedCookieAccount, 2)
  assert.deepEqual(accountARequests, ['/auth/token/refresh/'])
  assert.deepEqual(accountBRequests, ['/auth/login/'])
})

test('a refresh waiting for another window cannot send after its local session changes', async () => {
  const locks = lockManager()
  const held = deferred()
  const blocker = locks.request('testhub-auth-cookie', { mode: 'exclusive' }, () => held.promise)
  let calls = 0
  const store = windowStore(locks, async () => { calls++; return { data: { access: token('late') } } })
  const pending = store.refreshAccessToken()
  const settled = Promise.allSettled([pending])
  await turn()
  store.applySession({ access: token('new-account'), user: { id: 2 } })
  held.resolve()
  await blocker
  const [result] = await settled
  assert.equal(result.status, 'rejected')
  assert.equal(calls, 0, 'stale queued refresh must not rotate the new account cookie')
  assert.equal(store.user.value.id, 2)
})

test('logout waits for another window rotation before revoking the shared cookie', async () => {
  const locks = lockManager()
  const held = deferred()
  const events = []
  const a = windowStore(locks, async url => {
    events.push(url)
    await held.promise
    events.push('rotation-finished')
    return { data: { access: token('rotated') } }
  })
  const b = windowStore(locks, async url => { events.push(url); return { data: {} } })
  const refreshing = a.refreshAccessToken()
  await turn()
  const loggingOut = b.logout()
  await turn()
  const beforeRelease = [...events]
  held.resolve()
  await Promise.all([refreshing, loggingOut])
  assert.deepEqual(beforeRelease, ['/auth/token/refresh/'])
  assert.deepEqual(events, ['/auth/token/refresh/', 'rotation-finished', '/auth/logout/'])
  assert.equal(b.isAuthenticated.value, false)
})

test('SSO redemption waits for another window refresh before changing the shared cookie', async () => {
  const locks = lockManager()
  const held = deferred()
  const events = []
  const a = windowStore(locks, async url => {
    events.push(url)
    await held.promise
    events.push('refresh-set-cookie')
    return { data: { access: token('refreshed') } }
  })
  const b = windowStore(locks, async (url, payload) => {
    events.push(url)
    assert.deepEqual(JSON.parse(JSON.stringify(payload)), { action: 'redeem', code: 'synthetic-code' })
    return { data: { access: token('sso'), user: { id: 1, username: 'sso-user' } } }
  })
  const refreshing = a.refreshAccessToken()
  await turn()
  const redeeming = b.redeemExchangeCode('synthetic-code')
  await turn()
  const beforeRelease = [...events]
  held.resolve()
  await Promise.all([refreshing, redeeming])
  assert.deepEqual(beforeRelease, ['/auth/token/refresh/'])
  assert.deepEqual(events, ['/auth/token/refresh/', 'refresh-set-cookie', '/auth/exchange-token/'])
  assert.equal(b.user.value.username, 'sso-user')
  assert.equal(b.isAuthenticated.value, true)
})

test('queued SSO redemption cannot overwrite a newer local session', async () => {
  const locks = lockManager()
  const held = deferred()
  const blocker = locks.request('testhub-auth-cookie', { mode: 'exclusive' }, () => held.promise)
  let calls = 0
  const store = windowStore(locks, async () => {
    calls++
    return { data: { access: token('stale-sso'), user: { id: 1 } } }
  })
  const pending = store.redeemExchangeCode('stale-code')
  const settled = Promise.allSettled([pending])
  await turn()
  store.applySession({ access: token('newer', 2), user: { id: 2 } })
  held.resolve()
  await blocker
  const [result] = await settled
  assert.equal(result.status, 'rejected')
  assert.equal(calls, 0)
  assert.equal(store.user.value.id, 2)
})

test('without Web Locks the existing single-window refresh contract still works', async () => {
  let calls = 0
  const held = deferred()
  const store = windowStore(undefined, async () => {
    calls++
    await held.promise
    return { data: { access: token('fallback') } }
  })
  const a = store.refreshAccessToken()
  const b = store.refreshAccessToken()
  held.resolve()
  await Promise.all([a, b])
  assert.equal(calls, 1)
  assert.equal(store.isAuthenticated.value, true)
})
