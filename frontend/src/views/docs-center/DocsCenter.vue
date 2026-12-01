<template>
  <div class="docs-center">
    <!-- 左侧文档列表 -->
    <div class="docs-sidebar">
      <div class="sidebar-header">
        <h2>{{ $t('docs.title') }}</h2>
        <el-input
          v-model="keyword"
          :placeholder="$t('docs.searchPlaceholder')"
          clearable
          size="small"
          :prefix-icon="Search"
        />
      </div>
      <el-alert v-if="listError" :title="$t('docs.loadFailed')" type="error" :closable="false" show-icon>
        <el-button size="small" @click="fetchDocs">{{ $t('common.retry') }}</el-button>
      </el-alert>
      <el-scrollbar class="docs-list">
        <button
          v-for="doc in filteredDocs"
          :key="doc.name"
          type="button"
          class="doc-item"
          :class="{ active: currentDoc && currentDoc.name === doc.name }"
          :aria-pressed="currentDoc?.name === doc.name"
          @click="loadContent(doc)"
        >
          <div class="doc-title">{{ doc.title }}</div>
          <div class="doc-meta">{{ doc.name }}</div>
        </button>
        <el-empty v-if="!loading && !listError && filteredDocs.length === 0" :description="$t('docs.empty')" :image-size="60" />
      </el-scrollbar>
    </div>

    <!-- 右侧内容区 -->
    <div ref="contentRef" class="docs-content">
      <el-alert v-if="linkError" :title="linkError" type="warning" :closable="false" show-icon />
      <div v-if="contentLoading" class="content-loading" v-loading="true" />
      <el-alert
        v-else-if="contentError"
        :title="$t('docs.loadContentFailed', { name: currentDoc?.title || currentDoc?.name })"
        type="error" :closable="false" show-icon
      >
        <el-button size="small" @click="loadContent(currentDoc)">{{ $t('common.retry') }}</el-button>
      </el-alert>
      <div v-else-if="currentContent" class="markdown-body" @click="handleDocLink" v-html="renderedHtml" />
      <el-empty v-else :description="$t('docs.selectTip')" />
    </div>
  </div>
</template>

<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { Search } from '@element-plus/icons-vue'
import { renderSafeMarkdown } from '@/utils/safe-html'
import api from '@/utils/api'

const { t } = useI18n()

const docs = ref([])
const keyword = ref('')
const loading = ref(false)
const currentDoc = ref(null)
const currentContent = ref('')
const contentRef = ref(null)
const contentLoading = ref(false)
const listError = ref(false)
const contentError = ref(false)
const linkError = ref('')
let alive = true
let listRequest = 0
let contentRequest = 0

const filteredDocs = computed(() => {
  if (!keyword.value) return docs.value
  const kw = keyword.value.toLowerCase()
  return docs.value.filter(
    (d) => d.title.toLowerCase().includes(kw) || d.name.toLowerCase().includes(kw)
  )
})

const renderedHtml = computed(() => renderSafeMarkdown(currentContent.value, { allowTables: true }))

const fetchDocs = async () => {
  const request = ++listRequest
  loading.value = true
  listError.value = false
  try {
    const res = await api.get('/core/docs/')
    if (!alive || request !== listRequest) return
    docs.value = Array.isArray(res.data.items) ? res.data.items : []
  } catch {
    if (!alive || request !== listRequest) return
    docs.value = []
    listError.value = true
    ElMessage.error(t('docs.loadFailed'))
  } finally {
    if (alive && request === listRequest) loading.value = false
  }
}

const loadContent = async (doc) => {
  if (!doc || !alive) return
  const request = ++contentRequest
  const name = doc.name
  currentDoc.value = doc
  currentContent.value = ''
  contentError.value = false
  linkError.value = ''
  contentLoading.value = true
  const isCurrent = () => alive && request === contentRequest && currentDoc.value?.name === name
  try {
    const res = await api.get('/core/docs/content/', { params: { name } })
    if (!isCurrent()) return
    currentContent.value = res.data.content || ''
    return request
  } catch {
    if (!isCurrent()) return
    contentError.value = true
    ElMessage.error(t('docs.loadFailed'))
  } finally {
    if (isCurrent()) contentLoading.value = false
  }
}

// Resolve only against names advertised by the document-list API. A link can
// never broaden that whitelist into a filesystem path or arbitrary API URL.
const linkedDoc = (href) => {
  const rawPath = href.split(/[?#]/)[0]
  let path
  try { path = decodeURIComponent(rawPath).replace(/\\/g, '/') } catch { return null }
  const parts = path.startsWith('/') ? [] : (currentDoc.value?.name || '').split('/').slice(0, -1)
  for (const part of path.split('/')) {
    if (!part || part === '.') continue
    if (part === '..') {
      if (!parts.length) return null
      parts.pop()
    } else {
      parts.push(part)
    }
  }
  const name = parts.join('/')
  return docs.value.find(doc => doc.name === name) || null
}

const scrollToAnchor = (fragment) => {
  let target
  try { target = decodeURIComponent(fragment) } catch { return }
  if (!target || !contentRef.value) return
  const counts = new Map()
  // Sanitized Markdown has no caller-controlled IDs. Derive section slugs
  // from the rendered heading text and keep duplicate headings addressable.
  for (const heading of contentRef.value.querySelectorAll('h1,h2,h3,h4,h5,h6')) {
    const base = (heading.textContent || '').normalize('NFKC').toLowerCase().trim()
      .replace(/[^\p{L}\p{N}_\s-]/gu, '').replace(/\s/g, '-')
    const count = counts.get(base) || 0
    counts.set(base, count + 1)
    const slug = count ? `${base}-${count}` : base
    if (slug === target) {
      heading.scrollIntoView({ block: 'start' })
      return
    }
  }
}

const handleDocLink = async (event) => {
  const anchor = event.target?.closest?.('a')
  const href = anchor?.getAttribute('href') || ''
  if (href.startsWith('#')) {
    event.preventDefault()
    scrollToAnchor(href.slice(1))
    return
  }
  if (/^(?:[a-z][a-z\d+.-]*:|\/\/)/i.test(href) || !/\.md(?:[?#].*)?$/i.test(href)) return
  event.preventDefault()
  const doc = linkedDoc(href)
  if (!doc) {
    linkError.value = t('docs.linkUnavailable')
    return
  }
  const request = await loadContent(doc)
  await nextTick()
  if (!alive || !request || request !== contentRequest || currentDoc.value?.name !== doc.name) return
  const hashIndex = href.indexOf('#')
  if (hashIndex !== -1) scrollToAnchor(href.slice(hashIndex + 1))
}

onBeforeUnmount(() => {
  alive = false
  listRequest++
  contentRequest++
})

onMounted(() => {
  fetchDocs()
})
</script>

<style lang="scss" scoped>
.docs-center {
  display: flex;
  height: calc(100vh - 120px);
  gap: 16px;
  padding: 16px;
}

.docs-sidebar {
  width: 300px;
  flex-shrink: 0;
  background: #fff;
  border-radius: 8px;
  border: 1px solid #ebeef5;
  display: flex;
  flex-direction: column;

  .sidebar-header {
    padding: 16px 16px 12px;
    border-bottom: 1px solid #ebeef5;

    h2 {
      margin: 0 0 12px;
      font-size: 18px;
      color: #303133;
    }
  }

  .docs-list {
    flex: 1;
  }

  .doc-item {
    display: block;
    width: 100%;
    border: 0;
    background: #fff;
    font: inherit;
    text-align: left;
    padding: 10px 16px;
    cursor: pointer;
    border-bottom: 1px solid #f5f7fa;
    transition: background 0.2s;

    &:hover { background: #f5f7fa; }
    &:focus-visible { outline: 2px solid #1677ff; outline-offset: -2px; }
    &.active { background: #ecf5ff; border-left: 3px solid #409eff; }

    .doc-title {
      font-size: 14px;
      color: #303133;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }

    .doc-meta {
      font-size: 12px;
      color: #909399;
      margin-top: 2px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
  }
}

.docs-content {
  flex: 1;
  background: #fff;
  border-radius: 8px;
  border: 1px solid #ebeef5;
  overflow-y: auto;
  padding: 24px 32px;

  .content-loading {
    min-height: 200px;
  }
}

.markdown-body {
  line-height: 1.7;
  color: #303133;
  font-size: 14px;

  :deep(h1) { font-size: 26px; border-bottom: 1px solid #ebeef5; padding-bottom: 8px; margin: 16px 0; }
  :deep(h2) { font-size: 22px; border-bottom: 1px solid #f0f2f5; padding-bottom: 6px; margin: 20px 0 12px; }
  :deep(h3) { font-size: 18px; margin: 16px 0 8px; }
  :deep(h4) { font-size: 16px; margin: 12px 0 6px; }
  :deep(p) { margin: 8px 0; }
  :deep(blockquote) {
    margin: 12px 0;
    padding: 8px 16px;
    border-left: 4px solid #409eff;
    background: #f5f7fa;
    color: #606266;
  }
  :deep(code) {
    background: #f5f7fa;
    padding: 2px 6px;
    border-radius: 4px;
    font-family: Consolas, Monaco, monospace;
    font-size: 13px;
  }
  :deep(pre) {
    background: #282c34;
    color: #abb2bf;
    padding: 14px 16px;
    border-radius: 6px;
    overflow-x: auto;

    code {
      background: transparent;
      padding: 0;
      color: inherit;
    }
  }
  :deep(table) {
    border-collapse: collapse;
    margin: 12px 0;
    width: 100%;

    th, td {
      border: 1px solid #ebeef5;
      padding: 8px 12px;
      text-align: left;
    }
    th { background: #f5f7fa; font-weight: 600; }
    tr:nth-child(even) { background: #fafafa; }
  }
  :deep(a) { color: #409eff; text-decoration: none; }
  :deep(img) { max-width: 100%; }
  :deep(hr) { border: none; border-top: 1px solid #ebeef5; margin: 20px 0; }
}
</style>
