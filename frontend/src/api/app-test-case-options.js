import { getTestCaseList } from './app-automation'

const PAGE_SIZE = 100
const MAX_PAGES = 100
const MAX_CASES = PAGE_SIZE * MAX_PAGES

const unwrapPage = response => {
  let body = response?.data ?? response
  if (body?.success === false) throw new Error('Test case list request failed')
  if (body && !Array.isArray(body) && body.results === undefined && body.data !== undefined) body = body.data
  return body
}

const validateRows = (items, seen) => {
  if (!Array.isArray(items)) throw new Error('Invalid test case list')
  for (const item of items) {
    if (!item || typeof item !== 'object' || item.id === null || item.id === undefined) {
      throw new Error('Invalid test case identity')
    }
    const id = String(item.id)
    if (!/^[1-9][0-9]*$/.test(id) || seen.has(id)) {
      throw new Error('Test case pages changed; refresh the list')
    }
    seen.add(id)
  }
}

// Keep every request on the fixed API route; `next` is only a continuation signal.
export async function getAllAppTestCases(params = {}) {
  const rows = []
  const seen = new Set()
  let expectedCount

  for (let page = 1; page <= MAX_PAGES; page += 1) {
    const body = unwrapPage(await getTestCaseList({ ...params, page, page_size: PAGE_SIZE }))
    if (Array.isArray(body)) {
      if (page !== 1 || body.length > MAX_CASES) throw new Error('Test case list exceeds its bounded limit')
      validateRows(body, seen)
      return body
    }
    if (!body || !Array.isArray(body.results) || !Number.isSafeInteger(body.count)
        || body.count < 0 || body.count > MAX_CASES || body.results.length > PAGE_SIZE
        || !Object.prototype.hasOwnProperty.call(body, 'next')
        || (body.next !== null && typeof body.next !== 'string')) {
      throw new Error('Invalid test case pagination')
    }
    if (expectedCount === undefined) expectedCount = body.count
    if (body.count !== expectedCount) throw new Error('Test case pages changed; refresh the list')
    validateRows(body.results, seen)
    rows.push(...body.results)
    if (rows.length > expectedCount) throw new Error('Invalid test case pagination count')
    if (body.next === null || body.next === '') {
      if (rows.length !== expectedCount) throw new Error('Incomplete test case pages')
      return rows
    }
    if (!body.results.length || rows.length >= expectedCount || page === MAX_PAGES) {
      throw new Error('Incomplete test case pages')
    }
  }
  throw new Error('Test case list exceeds its bounded limit')
}
