import assert from 'node:assert/strict'
import test from 'node:test'
import * as XLSX from 'xlsx'

import { getBlobApiErrorMessage } from '../src/utils/blob-error-message.mjs'
import { loadSfcSetup } from './helpers/sfc-setup.mjs'

const icons = { Plus: {}, Search: {}, Download: {}, Delete: {}, Upload: {} }
const dayjs = { default: () => ({ format: () => '2026-01-01 00:00' }) }
const apiPages = { fetchAllApiPages: async () => [] }

async function loadCaseList(cases, apiOverrides = {}) {
  let workbookBytes
  const api = {
    get: async () => ({ data: { results: cases } }),
    ...apiOverrides,
  }
  const xlsx = {
    utils: XLSX.utils,
    writeFile(workbook) {
      workbookBytes = XLSX.write(workbook, { type: 'buffer', bookType: 'xlsx' })
    },
  }
  const instance = await loadSfcSetup('src/views/testcases/TestCaseList.vue', {
    '@/utils/api': { default: api },
    '@/utils/api-test-case-pagination.mjs': apiPages,
    '@/utils/blob-error-message.mjs': { getBlobApiErrorMessage },
    'dayjs': dayjs,
    'xlsx': xlsx,
    '@element-plus/icons-vue': icons,
    'vue-router': { useRouter: () => ({ push() {} }) },
  })
  return { instance, getWorkbook: () => XLSX.read(workbookBytes, { type: 'buffer' }) }
}

function blobApiError(message) {
  return Object.assign(new Error('Request failed'), {
    response: {
      status: 403,
      data: new Blob([JSON.stringify({ error: message })], { type: 'application/json' }),
    },
  })
}

test('testcase XLSX export preserves literal tags, commas, quotes, and newlines', async () => {
  const originalSteps = 'literal <br>, "quoted"\nsecond line'
  const { instance, getWorkbook } = await loadCaseList([{
    title: 'Export fidelity case',
    preconditions: 'literal <br>',
    steps: originalSteps,
    expected_result: 'first line\nsecond line',
    priority: 'high',
    test_type: 'functional',
    created_at: '2026-01-01T00:00:00Z',
  }])

  try {
    await instance.state.exportToExcel()
    const sheet = getWorkbook().Sheets['testcase.excelSheetName']
    assert.equal(sheet.F2.v, originalSteps)
    assert.equal(sheet.E2.v, 'literal <br>')
    assert.equal(sheet.G2.v, 'first line\nsecond line')
    assert.equal(instance.messages.at(-1).type, 'success')
  } finally {
    instance.dispose()
  }
})

test('testcase XLSX export reports Excel cell-limit errors instead of truncating', async () => {
  const { instance } = await loadCaseList([{
    title: 'Long export case',
    steps: 'click submit',
    expected_result: 'x'.repeat(32768),
    priority: 'high',
    test_type: 'functional',
    created_at: '2026-01-01T00:00:00Z',
  }])

  try {
    await instance.state.exportToExcel()
    assert.equal(instance.messages.at(-1).type, 'error')
    assert.match(instance.messages.at(-1).text, /32767/)
  } finally {
    instance.dispose()
  }
})

test('template download surfaces a JSON API error returned as a Blob', async () => {
  const { instance } = await loadCaseList([], { get: async () => { throw blobApiError('Template is unavailable') } })
  try {
    await instance.state.downloadImportTemplate()
    assert.deepEqual(instance.messages.at(-1), { type: 'error', text: 'Template is unavailable' })
  } finally {
    instance.dispose()
  }
})

test('failure report download surfaces a JSON API error returned as a Blob', async () => {
  const instance = await loadSfcSetup('src/views/testcases/TestCaseImportRecordList.vue', {
    '@/utils/api': { default: { get: async () => { throw blobApiError('Failure report is unavailable') } } },
    '@/utils/blob-error-message.mjs': { getBlobApiErrorMessage },
    'dayjs': dayjs,
    'vue-router': { useRouter: () => ({ push() {} }) },
  })

  try {
    await instance.state.downloadFailureReport({ failed_count: 1, id: 7, import_no: 'IMP' })
    assert.deepEqual(instance.messages.at(-1), { type: 'error', text: 'Failure report is unavailable' })
  } finally {
    instance.dispose()
  }
})
