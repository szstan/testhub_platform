function valueText(value) {
  if (value == null) return ''
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

function environmentValue(value) {
  if (value && typeof value === 'object' && !Array.isArray(value)) {
    return value.currentValue || value.initialValue || ''
  }
  return value
}

function resolveEnvironmentText(value, variables) {
  let text = String(value ?? '')
  for (const [key, rawValue] of Object.entries(variables || {})) {
    const placeholder = `{{${key}}}`
    text = text.replaceAll(placeholder, () => valueText(environmentValue(rawValue)))
  }
  if (/\{\{[^{}]*\}\}|\$\{[^{}]*\}/.test(text)) throw new Error('unresolved-variable')
  return text
}

function entries(value) {
  if (Array.isArray(value)) {
    return value.filter(item => item && item.enabled !== false && String(item.key || '').trim())
      .map(item => [String(item.key).trim(), item.value])
  }
  if (!value || typeof value !== 'object') return []
  return Object.entries(value).filter(([key]) => String(key).trim())
}

export function hasConfiguredWebSocketHeaders(headers) {
  return entries(headers).some(([key, value]) => String(key).trim() && value != null && String(value) !== '')
}

export function buildWebSocketUrl(requestUrl, params, variables = {}) {
  try {
    const resolvedUrl = resolveEnvironmentText(requestUrl, variables)
    const url = new URL(resolvedUrl)
    if (url.protocol === 'http:') url.protocol = 'ws:'
    else if (url.protocol === 'https:') url.protocol = 'wss:'
    else if (url.protocol !== 'ws:' && url.protocol !== 'wss:') throw new Error('invalid-protocol')

    for (const [rawKey, rawValue] of entries(params)) {
      const key = resolveEnvironmentText(rawKey, variables)
      const value = resolveEnvironmentText(valueText(rawValue), variables)
      url.searchParams.set(key, value)
    }
    return url.toString()
  } catch {
    throw new Error('invalid-websocket-request')
  }
}

export function prepareWebSocketMessage(type, content, file) {
  if (type === 'json') {
    try {
      const serialized = JSON.stringify(JSON.parse(String(content ?? '')))
      return { payload: serialized, display: serialized }
    } catch {
      throw new Error('invalid-websocket-json')
    }
  }
  if (type === 'binary') {
    if (typeof Blob === 'undefined' || !(file instanceof Blob)) throw new Error('missing-websocket-file')
    return {
      payload: file,
      display: `${file.name || 'Binary file'} (${file.size} bytes)`,
    }
  }
  return { payload: String(content ?? ''), display: String(content ?? '') }
}
