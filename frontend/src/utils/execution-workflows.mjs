const TERMINAL_EXECUTION_STATUSES = new Set([
  'cancelled', 'passed', 'succeeded', 'completed', 'failed', 'blocked', 'unsupported',
])

export const buildPlanRules = (form, t) => ({
  name: [{ required: true, message: t('execution.planNameRequired'), trigger: 'blur' }],
  projects: [{ required: true, message: t('execution.projectsRequired'), trigger: 'change' }],
  testcases: [{
    required: true,
    message: t('execution.testcasesRequired'),
    trigger: 'change',
    validator: (_rule, value, callback) => {
      if (!form.projects?.length) callback(new Error(t('execution.selectProjectBeforeTestcases')))
      else if (!value?.length) callback(new Error(t('execution.testcasesRequired')))
      else callback()
    },
  }],
})

export const executionRequestFingerprint = ({ actorId, project, sourceType, sourceId }) => (
  JSON.stringify([String(actorId ?? ''), String(project || ''), String(sourceType || ''), String(sourceId || '')])
)

export const newExecutionIdempotencyKey = () => {
  const cryptoProvider = globalThis.crypto
  if (typeof cryptoProvider?.randomUUID === 'function') return cryptoProvider.randomUUID()
  if (typeof cryptoProvider?.getRandomValues === 'function') {
    const bytes = cryptoProvider.getRandomValues(new Uint8Array(16))
    return Array.from(bytes, value => value.toString(16).padStart(2, '0')).join('')
  }
  throw new Error('Secure random generation is unavailable')
}

const STORAGE_KEY = 'testhub.execution.pending-submission.v1'

export const createOrResumeExecutionRequest = (storage, fingerprint, createKey = newExecutionIdempotencyKey) => {
  const stored = storage.getItem(STORAGE_KEY)
  if (stored) {
    try {
      const previous = JSON.parse(stored)
      if (previous.fingerprint === fingerprint && typeof previous.key === 'string' && previous.key) return previous
    } catch {
      storage.removeItem(STORAGE_KEY)
    }
  }
  const operation = { fingerprint, key: createKey(), jobId: null }
  storage.setItem(STORAGE_KEY, JSON.stringify(operation))
  return operation
}

export const saveExecutionJobId = (storage, operation, jobId) => {
  const updated = { ...operation, jobId: String(jobId) }
  storage.setItem(STORAGE_KEY, JSON.stringify(updated))
  return updated
}

export const clearExecutionRequest = storage => storage.removeItem(STORAGE_KEY)

export const shouldPollExecutionTimeline = (visible, selectedJobId, timeline) => {
  if (!visible || !selectedJobId) return false
  const job = timeline?.job
  return !job || !TERMINAL_EXECUTION_STATUSES.has(job.final_status || job.status)
}

export const safeArtifactHref = reference => {
  const value = String(reference ?? '')
  if (!value || /[\u0000-\u001f\u007f\\]/.test(value)) return null
  const raw = value.trim()
  if (!raw || raw.startsWith('//')) return null
  if (!/^[a-z][a-z\d+.-]*:/i.test(raw)) return raw
  try {
    const parsed = new URL(raw)
    if (!['http:', 'https:'].includes(parsed.protocol) || parsed.username || parsed.password) return null
    return parsed.href
  } catch {
    return null
  }
}

export const copyArtifactReference = async (reference, clipboard = globalThis.navigator?.clipboard) => {
  const value = String(reference || '')
  if (!value) throw new Error('Artifact reference is empty')
  if (typeof clipboard?.writeText !== 'function') throw new Error('Clipboard API is unavailable')
  await clipboard.writeText(value)
  return true
}
