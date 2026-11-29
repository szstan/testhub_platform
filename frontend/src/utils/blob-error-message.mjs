const messageFrom = (data) => {
  if (!data || typeof data !== 'object') return ''
  for (const field of ['error', 'detail', 'message']) {
    const message = data[field]
    if (typeof message === 'string' && message.trim()) return message.trim()
  }
  return ''
}

export async function getBlobApiErrorMessage(error, fallback = '') {
  const data = error?.response?.data
  if (typeof Blob !== 'undefined' && data instanceof Blob) {
    try {
      return messageFrom(JSON.parse(await data.text())) || fallback
    } catch {
      return fallback
    }
  }
  return messageFrom(data) || fallback
}
