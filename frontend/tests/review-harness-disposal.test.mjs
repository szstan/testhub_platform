import assert from 'node:assert/strict'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { test } from 'node:test'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

test('SFC harness disposal invokes each lifecycle hook once, including explicit early disposal', async t => {
  const fixtureDirectory = await mkdtemp(join(tmpdir(), 'testhub-sfc-disposal-'))
  t.after(() => rm(fixtureDirectory, { recursive: true, force: true }))
  const fixturePath = join(fixtureDirectory, 'DisposalProbe.vue')
  const hooks = { beforeUnmount: 0, unmounted: 0, scopeDispose: 0, order: [] }
  await writeFile(fixturePath, `
    <script setup>
    import { onBeforeUnmount, onUnmounted, onScopeDispose } from 'vue'
    onBeforeUnmount(() => { globalThis.disposalHooks.order.push('before'); throw new Error('fixture cleanup') })
    onBeforeUnmount(() => { globalThis.disposalHooks.beforeUnmount += 1; globalThis.disposalHooks.order.push('before-2') })
    onScopeDispose(() => { globalThis.disposalHooks.scopeDispose += 1; globalThis.disposalHooks.order.push('scope') })
    onUnmounted(() => { globalThis.disposalHooks.unmounted += 1; globalThis.disposalHooks.order.push('unmounted') })
    </script>
  `)

  const harness = await loadSfcSetup(fixturePath, {}, { disposalHooks: hooks })
  t.after(harness.dispose)
  harness.dispose()
  harness.dispose()

  assert.deepEqual(hooks, {
    beforeUnmount: 1,
    unmounted: 1,
    scopeDispose: 1,
    order: ['before', 'before-2', 'scope', 'unmounted'],
  })
})
