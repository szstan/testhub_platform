const memoryStores = new Map([
  ['localStorage', new Map()],
  ['sessionStorage', new Map()],
])
const fallbackKeys = new Map([
  ['localStorage', new Set()],
  ['sessionStorage', new Set()],
])
const adapters = new Map()

const normalizeKey = key => String(key)

const resolveNativeStorage = name => {
  try {
    return globalThis?.[name]
  } catch {
    return undefined
  }
}

const createStorageAdapter = name => {
  const memory = memoryStores.get(name)
  const fallback = fallbackKeys.get(name)

  const adapter = {
    getItem(key) {
      const normalizedKey = normalizeKey(key)
      try {
        const nativeStorage = resolveNativeStorage(name)
        if (!nativeStorage || typeof nativeStorage.getItem !== 'function') throw new Error('Storage unavailable')
        const value = nativeStorage.getItem(key)
        if (fallback.has(normalizedKey) && value == null) {
          return memory.get(normalizedKey) ?? null
        }
        if (value == null) {
          memory.delete(normalizedKey)
          fallback.delete(normalizedKey)
          return null
        }
        memory.set(normalizedKey, String(value))
        fallback.delete(normalizedKey)
        return value
      } catch {
        return memory.get(normalizedKey) ?? null
      }
    },

    setItem(key, value) {
      const normalizedKey = normalizeKey(key)
      const normalizedValue = String(value)
      try {
        const nativeStorage = resolveNativeStorage(name)
        if (!nativeStorage || typeof nativeStorage.setItem !== 'function') throw new Error('Storage unavailable')
        nativeStorage.setItem(key, normalizedValue)
        memory.set(normalizedKey, normalizedValue)
        fallback.delete(normalizedKey)
      } catch {
        memory.set(normalizedKey, normalizedValue)
        fallback.add(normalizedKey)
      }
    },

    removeItem(key) {
      const normalizedKey = normalizeKey(key)
      try {
        const nativeStorage = resolveNativeStorage(name)
        if (!nativeStorage || typeof nativeStorage.removeItem !== 'function') throw new Error('Storage unavailable')
        nativeStorage.removeItem(key)
      } catch {
        // The in-memory copy still needs to be removed when native storage is unavailable.
      }
      memory.delete(normalizedKey)
      fallback.delete(normalizedKey)
    },

    clear() {
      try {
        const nativeStorage = resolveNativeStorage(name)
        if (!nativeStorage || typeof nativeStorage.clear !== 'function') throw new Error('Storage unavailable')
        nativeStorage.clear()
      } catch {
        // Continue clearing the fallback state below.
      }
      memory.clear()
      fallback.clear()
    },
  }

  return adapter
}

export function getSafeStorage(name = 'localStorage') {
  if (!memoryStores.has(name)) throw new RangeError(`Unsupported storage: ${name}`)
  if (!adapters.has(name)) adapters.set(name, createStorageAdapter(name))
  return adapters.get(name)
}
