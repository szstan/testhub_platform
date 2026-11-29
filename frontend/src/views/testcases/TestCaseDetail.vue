<template>
  <div class="page-container">
    <div class="page-header">
      <h1 class="page-title">{{ $t('testcase.detail') }}</h1>
      <div class="header-actions">
        <el-button @click="$router.back()">{{ $t('common.back') }}</el-button>
        <el-button v-if="canWrite" type="primary" @click="editTestCase">{{ $t('common.edit') }}</el-button>
      </div>
    </div>

    <el-skeleton v-if="loading && !testcase" :rows="8" animated />
    <div v-else-if="detailError" class="error-state">
      <el-alert
        :title="$t('testcase.fetchDetailFailed')"
        type="error"
        :closable="false"
        show-icon
      />
      <el-button link type="primary" @click="fetchTestCase">{{ $t('testcase.retry') }}</el-button>
    </div>

    <template v-else-if="testcase">
      <div class="detail-content">
        <el-descriptions :column="2" border>
          <el-descriptions-item :label="$t('testcase.caseTitle')" :span="2">{{ testcase.title }}</el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.priority')">
            <el-tag :class="`priority-tag ${testcase.priority}`">{{ getPriorityText(testcase.priority) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.testType')">{{ getTypeText(testcase.test_type) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.project')">{{ testcase.project?.name || $t('testcase.noProject') }}</el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.relatedVersions')" :span="2">
            <div v-if="testcase.versions?.length" class="version-tags">
              <el-tag
                v-for="version in testcase.versions"
                :key="version.id"
                size="small"
                :type="version.is_baseline ? 'warning' : 'info'"
              >
                {{ version.name }}
              </el-tag>
            </div>
            <span v-else class="muted">{{ $t('testcase.noVersion') }}</span>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.author')">{{ testcase.author?.username || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.createdAt')">{{ formatDate(testcase.created_at) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.caseDescription')" :span="2">
            <div class="plain-text">{{ testcase.description || $t('testcase.noDescription') }}</div>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.preconditions')" :span="2">
            <div class="plain-text">{{ testcase.preconditions || $t('testcase.none') }}</div>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.steps')" :span="2">
            <div class="plain-text">{{ testcase.steps || $t('testcase.none') }}</div>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('testcase.expectedResult')" :span="2">
            <div class="plain-text">{{ testcase.expected_result || $t('testcase.none') }}</div>
          </el-descriptions-item>
        </el-descriptions>
      </div>

      <section class="detail-section" aria-labelledby="revision-heading">
        <div class="section-heading">
          <h2 id="revision-heading">{{ $t('testcase.revisionHistory') }}</h2>
          <el-button link @click="fetchRevisions" :loading="revisionsLoading">{{ $t('testcase.refreshWorkflow') }}</el-button>
        </div>
        <el-alert v-if="revisionsError" :title="$t('testcase.loadRevisionsFailed')" type="error" :closable="false" show-icon />
        <el-skeleton v-else-if="revisionsLoading" :rows="3" animated />
        <el-empty v-else-if="revisions.length === 0" :description="$t('testcase.noRevisions')" />
        <el-collapse v-else>
          <el-collapse-item v-for="revision in revisions" :key="revision.id" :name="revision.id">
            <template #title>
              <span class="revision-title">
                {{ $t('testcase.revisionNumber', { number: revision.revision }) }}
                <span class="muted">{{ revision.changed_by?.username || '-' }} · {{ formatDate(revision.created_at) }}</span>
              </span>
            </template>
            <pre class="revision-snapshot">{{ formatSnapshot(revision.snapshot) }}</pre>
          </el-collapse-item>
        </el-collapse>
        <el-pagination
          v-if="revisionPage.total > revisionPage.pageSize"
          v-model:current-page="revisionPage.page"
          :page-size="revisionPage.pageSize"
          :total="revisionPage.total"
          layout="prev, pager, next"
          @current-change="fetchRevisions"
        />
      </section>

      <section class="detail-section" aria-labelledby="comments-heading">
        <div class="section-heading">
          <h2 id="comments-heading">{{ $t('testcase.comments') }}</h2>
          <el-button link @click="fetchComments" :loading="commentsLoading">{{ $t('testcase.refreshWorkflow') }}</el-button>
        </div>
        <el-form v-if="canWrite" class="workflow-form" @submit.prevent="submitComment">
          <el-input
            v-model="commentContent"
            type="textarea"
            :rows="3"
            :placeholder="$t('testcase.commentPlaceholder')"
          />
          <el-button type="primary" :loading="commentSubmitting" :disabled="!commentContent.trim()" @click="submitComment">
            {{ $t('testcase.addComment') }}
          </el-button>
        </el-form>
        <el-alert v-if="commentsError" :title="$t('testcase.loadCommentsFailed')" type="error" :closable="false" show-icon />
        <el-skeleton v-else-if="commentsLoading" :rows="2" animated />
        <el-empty v-else-if="comments.length === 0" :description="$t('testcase.noComments')" />
        <ul v-else class="workflow-list">
          <li v-for="comment in comments" :key="comment.id">
            <div class="workflow-meta">
              <strong>{{ comment.author?.username || '-' }}</strong>
              <time>{{ formatDate(comment.created_at) }}</time>
            </div>
            <div class="plain-text">{{ comment.content }}</div>
          </li>
        </ul>
        <el-pagination
          v-if="commentPage.total > commentPage.pageSize"
          v-model:current-page="commentPage.page"
          :page-size="commentPage.pageSize"
          :total="commentPage.total"
          layout="prev, pager, next"
          @current-change="fetchComments"
        />
      </section>

      <section class="detail-section" aria-labelledby="attachments-heading">
        <div class="section-heading">
          <h2 id="attachments-heading">{{ $t('testcase.attachments') }}</h2>
          <el-button link @click="fetchAttachments" :loading="attachmentsLoading">{{ $t('testcase.refreshWorkflow') }}</el-button>
        </div>
        <div v-if="canWrite" class="workflow-form attachment-form">
          <el-upload
            ref="attachmentUploadRef"
            :auto-upload="false"
            :show-file-list="false"
            :on-change="handleAttachmentChange"
          >
            <el-button>{{ $t('testcase.chooseAttachment') }}</el-button>
          </el-upload>
          <span class="selected-file">{{ selectedAttachment?.name || $t('testcase.noAttachmentSelected') }}</span>
          <el-button type="primary" :loading="attachmentUploading" :disabled="!selectedAttachment" @click="uploadAttachment">
            {{ $t('testcase.uploadAttachment') }}
          </el-button>
        </div>
        <el-alert v-if="attachmentsError" :title="$t('testcase.loadAttachmentsFailed')" type="error" :closable="false" show-icon />
        <el-skeleton v-else-if="attachmentsLoading" :rows="2" animated />
        <el-empty v-else-if="attachments.length === 0" :description="$t('testcase.noAttachments')" />
        <ul v-else class="workflow-list">
          <li v-for="attachment in attachments" :key="attachment.id" class="attachment-row">
            <div>
              <strong>{{ attachment.name }}</strong>
              <div class="workflow-meta">
                <span>{{ attachment.uploaded_by?.username || '-' }}</span>
                <time>{{ formatDate(attachment.uploaded_at) }}</time>
              </div>
            </div>
            <el-button link type="primary" @click="downloadAttachment(attachment)">{{ $t('testcase.downloadAttachment') }}</el-button>
          </li>
        </ul>
      </section>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, onBeforeUnmount, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import api from '@/utils/api'
import dayjs from 'dayjs'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const testcase = ref(null)
const loading = ref(false)
const detailError = ref(false)
const revisions = ref([])
const revisionsLoading = ref(false)
const revisionsError = ref(false)
const comments = ref([])
const commentsLoading = ref(false)
const commentsError = ref(false)
const commentContent = ref('')
const commentSubmitting = ref(false)
const attachments = ref([])
const attachmentsLoading = ref(false)
const attachmentsError = ref(false)
const selectedAttachment = ref(null)
const attachmentUploadRef = ref(null)
const attachmentUploading = ref(false)
const pageSize = 20
const revisionPage = reactive({ page: 1, pageSize, total: 0 })
const commentPage = reactive({ page: 1, pageSize, total: 0 })
let disposed = false
const canWrite = computed(() => !disposed && String(testcase.value?.id) === String(route.params.id) && testcase.value?.project?.can_write === true)
let caseRequestSequence = 0
let revisionRequestSequence = 0
let commentRequestSequence = 0
let attachmentRequestSequence = 0

const isCurrentCase = (sequence, caseId) => !disposed && sequence === caseRequestSequence && String(route.params.id) === String(caseId)

const fetchTestCase = async () => {
  if (disposed) return
  const caseId = route.params.id
  const sequence = ++caseRequestSequence
  revisionRequestSequence += 1
  commentRequestSequence += 1
  attachmentRequestSequence += 1
  testcase.value = null
  revisions.value = []
  comments.value = []
  attachments.value = []
  revisionPage.page = commentPage.page = 1
  revisionPage.total = commentPage.total = 0
  commentContent.value = ''
  commentSubmitting.value = false
  attachmentUploading.value = false
  selectedAttachment.value = null
  attachmentUploadRef.value?.clearFiles?.()
  loading.value = true
  detailError.value = false
  try {
    const response = await api.get(`/testcases/${caseId}/`)
    if (!isCurrentCase(sequence, caseId)) return
    if (String(response.data?.id) !== String(caseId)) throw new Error('Unexpected testcase response')
    testcase.value = response.data
    await Promise.all([
      fetchRevisions({ caseId, caseSequence: sequence }),
      fetchComments({ caseId, caseSequence: sequence }),
      fetchAttachments({ caseId, caseSequence: sequence }),
    ])
  } catch (error) {
    if (isCurrentCase(sequence, caseId)) detailError.value = true
  } finally {
    if (isCurrentCase(sequence, caseId)) loading.value = false
  }
}

const fetchRevisions = async ({ caseId = route.params.id, caseSequence = caseRequestSequence } = {}) => {
  const requestSequence = ++revisionRequestSequence
  revisionsLoading.value = true
  revisionsError.value = false
  try {
    const response = await api.get('/executions/testcase-revisions/', {
      params: { test_case: caseId, ordering: '-revision', page: revisionPage.page, page_size: revisionPage.pageSize },
    })
    if (!isCurrentCase(caseSequence, caseId) || requestSequence !== revisionRequestSequence) return
    const data = response.data
    const rows = Array.isArray(data) ? data : (Array.isArray(data?.results) ? data.results : [])
    const total = Array.isArray(data) ? rows.length : Number(data?.count ?? rows.length)
    const lastPage = Math.max(1, Math.ceil(total / revisionPage.pageSize))
    if (revisionPage.page > lastPage) {
      revisionPage.page = lastPage
      await fetchRevisions({ caseId, caseSequence })
      return
    }
    revisions.value = rows
    revisionPage.total = total
  } catch (error) {
    if (isCurrentCase(caseSequence, caseId) && requestSequence === revisionRequestSequence) revisionsError.value = true
  } finally {
    if (isCurrentCase(caseSequence, caseId) && requestSequence === revisionRequestSequence) revisionsLoading.value = false
  }
}

const fetchComments = async ({ caseId = route.params.id, caseSequence = caseRequestSequence } = {}) => {
  const requestSequence = ++commentRequestSequence
  commentsLoading.value = true
  commentsError.value = false
  try {
    const response = await api.get(`/testcases/${caseId}/comments/`, {
      params: { page: commentPage.page, page_size: commentPage.pageSize },
    })
    if (!isCurrentCase(caseSequence, caseId) || requestSequence !== commentRequestSequence) return
    const data = response.data
    const rows = Array.isArray(data) ? data : (Array.isArray(data?.results) ? data.results : [])
    const total = Array.isArray(data) ? rows.length : Number(data?.count ?? rows.length)
    const lastPage = Math.max(1, Math.ceil(total / commentPage.pageSize))
    if (commentPage.page > lastPage) {
      commentPage.page = lastPage
      await fetchComments({ caseId, caseSequence })
      return
    }
    comments.value = rows
    commentPage.total = total
  } catch (error) {
    if (isCurrentCase(caseSequence, caseId) && requestSequence === commentRequestSequence) commentsError.value = true
  } finally {
    if (isCurrentCase(caseSequence, caseId) && requestSequence === commentRequestSequence) commentsLoading.value = false
  }
}

const fetchAttachments = async ({ caseId = route.params.id, caseSequence = caseRequestSequence } = {}) => {
  const requestSequence = ++attachmentRequestSequence
  attachmentsLoading.value = true
  attachmentsError.value = false
  try {
    const response = await api.get(`/testcases/${caseId}/attachments/`)
    if (!isCurrentCase(caseSequence, caseId) || requestSequence !== attachmentRequestSequence) return
    const data = response.data
    attachments.value = Array.isArray(data) ? data : data?.results || []
  } catch (error) {
    if (isCurrentCase(caseSequence, caseId) && requestSequence === attachmentRequestSequence) attachmentsError.value = true
  } finally {
    if (isCurrentCase(caseSequence, caseId) && requestSequence === attachmentRequestSequence) attachmentsLoading.value = false
  }
}

const editTestCase = () => {
  if (!canWrite.value) return
  router.push(`/ai-generation/testcases/${route.params.id}/edit`)
}

const submitComment = async () => {
  const content = commentContent.value.trim()
  if (!canWrite.value || !content || commentSubmitting.value) return
  const caseId = route.params.id
  const caseSequence = caseRequestSequence
  commentSubmitting.value = true
  try {
    await api.post(`/testcases/${caseId}/comments/`, { content })
    if (!isCurrentCase(caseSequence, caseId)) return
    commentContent.value = ''
    ElMessage.success(t('testcase.commentAdded'))
    await fetchComments({ caseId, caseSequence })
  } catch (error) {
    if (isCurrentCase(caseSequence, caseId)) ElMessage.error(error.response?.data?.detail || t('testcase.addCommentFailed'))
  } finally {
    if (isCurrentCase(caseSequence, caseId)) commentSubmitting.value = false
  }
}

const handleAttachmentChange = (uploadFile) => {
  selectedAttachment.value = uploadFile.raw || null
}

const uploadAttachment = async () => {
  if (!canWrite.value || !selectedAttachment.value || attachmentUploading.value) return
  const caseId = route.params.id
  const caseSequence = caseRequestSequence
  attachmentUploading.value = true
  try {
    const formData = new FormData()
    formData.append('file', selectedAttachment.value)
    formData.append('name', selectedAttachment.value.name || '')
    await api.post(`/testcases/${caseId}/attachments/`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
    if (!isCurrentCase(caseSequence, caseId)) return
    selectedAttachment.value = null
    attachmentUploadRef.value?.clearFiles()
    ElMessage.success(t('testcase.attachmentUploaded'))
    await fetchAttachments({ caseId, caseSequence })
  } catch (error) {
    if (isCurrentCase(caseSequence, caseId)) ElMessage.error(error.response?.data?.detail || t('testcase.uploadAttachmentFailed'))
  } finally {
    if (isCurrentCase(caseSequence, caseId)) attachmentUploading.value = false
  }
}

const downloadAttachment = async (attachment) => {
  const caseId = route.params.id
  const caseSequence = caseRequestSequence
  try {
    const response = await api.get(
      `/testcases/${caseId}/attachments/${attachment.id}/download/`,
      { responseType: 'blob' }
    )
    if (!isCurrentCase(caseSequence, caseId)) return
    const url = window.URL.createObjectURL(response.data)
    const link = document.createElement('a')
    const safeName = String(attachment.name || '').split(/[\\/]/).pop().replace(/[\u0000-\u001f\u007f]/g, '').trim()
    link.href = url
    link.download = safeName || `attachment-${attachment.id}`
    document.body.appendChild(link)
    link.click()
    document.body.removeChild(link)
    setTimeout(() => window.URL.revokeObjectURL(url), 0)
  } catch (error) {
    ElMessage.error(t('testcase.downloadAttachmentFailed'))
  }
}

const getPriorityText = (priority) => {
  const textMap = {
    low: t('testcase.low'),
    medium: t('testcase.medium'),
    high: t('testcase.high'),
    critical: t('testcase.critical')
  }
  return textMap[priority] || priority
}

const getTypeText = (type) => {
  const textMap = {
    functional: t('testcase.functional'),
    integration: t('testcase.integration'),
    api: t('testcase.api'),
    ui: t('testcase.ui'),
    performance: t('testcase.performance'),
    security: t('testcase.security')
  }
  return textMap[type] || '-'
}

const formatDate = (dateString) => dateString ? dayjs(dateString).format('YYYY-MM-DD HH:mm') : '-'
const formatSnapshot = (snapshot) => {
  const serialized = JSON.stringify(snapshot || {}, null, 2)
  const maxLength = 4000
  return serialized.length > maxLength
    ? `${serialized.slice(0, maxLength)}\n[${t('testcase.snapshotTruncated')}]`
    : serialized
}

watch(() => route.params.id, fetchTestCase, { flush: 'sync' })
onMounted(fetchTestCase)
onBeforeUnmount(() => {
  disposed = true
  caseRequestSequence += 1
  revisionRequestSequence += 1
  commentRequestSequence += 1
  attachmentRequestSequence += 1
  testcase.value = null
})
</script>

<style lang="scss" scoped>
.page-container {
  padding: 20px;
}

.page-header,
.header-actions,
.section-heading,
.workflow-form,
.attachment-row,
.workflow-meta {
  display: flex;
  align-items: center;
}

.page-header,
.section-heading,
.attachment-row {
  justify-content: space-between;
}

.page-header {
  margin-bottom: 20px;
}

.page-title {
  margin: 0;
}

.header-actions,
.workflow-form {
  gap: 10px;
}

.detail-content {
  overflow: auto;
}

.detail-section {
  padding: 20px 0;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.error-state .el-button {
  margin-top: 8px;
}

.section-heading {
  margin-bottom: 12px;
}

.section-heading h2 {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
}

.plain-text {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  line-height: 1.6;
}

.workflow-form {
  margin-bottom: 16px;
}

.workflow-list {
  margin: 0;
  padding: 0;
  list-style: none;
}

.workflow-list li {
  padding: 12px 0;
  border-top: 1px solid var(--el-border-color-lighter);
}

.workflow-meta {
  gap: 12px;
  margin: 4px 0 8px;
  color: var(--el-text-color-secondary);
  font-size: 13px;
}

.attachment-row {
  gap: 16px;
}

.selected-file,
.muted {
  color: var(--el-text-color-secondary);
}

.version-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.revision-title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}

.revision-snapshot {
  max-height: 360px;
  overflow: auto;
  padding: 12px;
  background: var(--el-fill-color-light);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.priority-tag {
  &.low { color: #67c23a; }
  &.medium { color: #e6a23c; }
  &.high { color: #f56c6c; }
  &.critical { color: #f56c6c; font-weight: bold; }
}

@media (max-width: 768px) {
  .page-container {
    padding: 12px;
  }

  .page-header,
  .workflow-form,
  .attachment-row {
    align-items: stretch;
    flex-direction: column;
  }

  .section-heading {
    align-items: flex-start;
  }
}
</style>
