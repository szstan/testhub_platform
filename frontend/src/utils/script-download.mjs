const scriptExtension = language => {
  if (language === 'python') return 'py'
  if (language === 'javascript') return 'js'
  return 'txt'
}

const safeBaseName = value => String(value || 'script')
  .trim()
  .replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_')
  .replace(/^\.+/, '')
  .slice(0, 120) || 'script'

export function downloadScriptFile(script, environment = globalThis) {
  const documentRef = environment.document
  const urlRef = environment.URL
  const BlobRef = environment.Blob
  if (!documentRef?.createElement || !urlRef?.createObjectURL || !BlobRef) {
    throw new Error('Script export is unavailable in this environment')
  }

  const fileName = `${safeBaseName(script?.name)}.${scriptExtension(script?.language)}`
  const blob = new BlobRef([String(script?.content ?? '')], { type: 'text/plain;charset=utf-8' })
  const url = urlRef.createObjectURL(blob)
  const link = documentRef.createElement('a')
  link.href = url
  link.download = fileName
  link.hidden = true
  documentRef.body.appendChild(link)
  try {
    link.click()
  } finally {
    link.remove()
    const schedule = environment.setTimeout || setTimeout
    schedule(() => urlRef.revokeObjectURL(url), 0)
  }
  return fileName
}
