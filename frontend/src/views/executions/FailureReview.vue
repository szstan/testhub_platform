<template>
  <div class="failure-review">
    <div class="page-header">
      <div><h1>{{ $t('execution.failureReview.title') }}</h1><p>{{ $t('execution.failureReview.subtitle') }}</p></div>
      <el-button type="primary" :loading="loading" @click="load">{{ $t('common.refresh') }}</el-button>
    </div>
    <el-alert v-if="loadError" type="error" :closable="false" :title="loadError" class="review-message" />
    <el-alert
      v-if="loadedJob && !currentJobCanWrite"
      type="info"
      :closable="false"
      :title="message('execution.failureReview.readOnly', 'This project is read-only for your account; failure feedback cannot be saved.')"
      class="review-message"
    />
    <el-form inline @submit.prevent="load">
      <el-form-item :label="$t('execution.failureReview.jobId')"><el-input-number v-model="jobId" :min="1" :controls="false" /></el-form-item>
      <el-form-item><el-button type="primary" @click="load">{{ $t('common.search') }}</el-button></el-form-item>
    </el-form>
    <el-card shadow="never" v-loading="loading">
      <el-table :data="clusters" row-key="signature">
        <el-table-column prop="category" :label="$t('execution.failureReview.category')" width="150" />
        <el-table-column prop="subtype" :label="$t('execution.failureReview.subtype')" width="150" />
        <el-table-column prop="count" :label="$t('execution.failureReview.count')" width="90" />
        <el-table-column prop="signature" :label="$t('execution.failureReview.signature')" width="200" show-overflow-tooltip />
        <el-table-column prop="sample_message" :label="$t('execution.failureReview.message')" show-overflow-tooltip />
        <el-table-column :label="$t('execution.failureReview.actions')" width="180">
          <template #default="scope"><el-button link type="primary" :disabled="!currentJobCanWrite" @click="openReview(scope.row)">{{ $t('execution.failureReview.review') }}</el-button></template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!loading && !loadError && !clusters.length" :description="$t('execution.failureReview.empty')" />
    </el-card>
    <el-dialog v-model="dialogVisible" :title="$t('execution.failureReview.dialogTitle')" width="520px">
      <el-form label-width="120px">
        <el-form-item :label="$t('execution.failureReview.category')"><el-select v-model="reviewForm.category"><el-option v-for="item in categories" :key="item" :label="item" :value="item" /></el-select></el-form-item>
        <el-form-item :label="$t('execution.failureReview.caseKey')"><el-input v-model="reviewForm.case_key" /></el-form-item>
        <el-form-item :label="$t('execution.failureReview.note')"><el-input v-model="reviewForm.note" type="textarea" :rows="4" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="dialogVisible = false">{{ $t('common.cancel') }}</el-button><el-button type="primary" :loading="saving" :disabled="!currentJobCanWrite" @click="saveReview">{{ $t('common.save') }}</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import api from '@/utils/api'

const { t } = useI18n()

const route = useRoute()
let disposed = false
let loadSequence = 0
let loadedScope = null
const jobId = ref(null)
const loadedJob = ref(null)
const currentJobCanWrite = computed(() => Boolean(loadedScope?.()) && String(loadedJob.value?.id ?? '') === String(jobId.value ?? '') && loadedJob.value?.can_write === true)
const clusters = ref([])
const loading = ref(false)
const loadError = ref('')
const saving = ref(false)
const dialogVisible = ref(false)
const reviewForm = ref({ category: 'UNKNOWN', case_key: '', signature: '', note: '' })
const categories = ['PRODUCT', 'TEST', 'ENVIRONMENT', 'INFRASTRUCTURE', 'DATA', 'PERFORMANCE', 'TIMEOUT', 'UNKNOWN']

const message = (key, fallback) => {
  const translated = t(key)
  return translated === key ? fallback : translated
}

const resetJob = () => {
  loadSequence++
  loadedScope = null
  loadedJob.value = null
  clusters.value = []
  loading.value = false
  saving.value = false
  dialogVisible.value = false
  loadError.value = ''
}

const load = async () => {
  if (disposed) return
  const id = Number(jobId.value)
  if (!Number.isSafeInteger(id) || id <= 0) {
    resetJob()
    loadError.value = message('execution.failureReview.invalidJob', 'Enter a valid Job ID.')
    return
  }
  const sequence = ++loadSequence
  const isCurrent = () => !disposed && sequence === loadSequence && Number(jobId.value) === id
  loadedScope = null
  loading.value = true
  loadError.value = ''
  clusters.value = []
  loadedJob.value = null
  try {
    const [jobResponse, analysisResponse] = await Promise.all([
      api.get(`/executions/jobs/${id}/`),
      api.get(`/executions/jobs/${id}/failure-analysis/`)
    ])
    if (!isCurrent()) return
    if (Number(jobResponse.data?.id) !== id) throw new Error('Invalid job response')
    loadedScope = isCurrent
    loadedJob.value = jobResponse.data
    clusters.value = Array.isArray(analysisResponse.data?.clusters) ? analysisResponse.data.clusters : []
  } catch (error) {
    if (!isCurrent()) return
    loadError.value = error.response?.data?.detail || message('execution.failureReview.loadFailed', 'Unable to load failure analysis for this job.')
    ElMessage.error(loadError.value)
  } finally {
    if (isCurrent()) loading.value = false
  }
}

watch(jobId, resetJob, { flush: 'sync' })

watch(() => route.query.job, value => {
  const raw = Array.isArray(value) ? value[0] : value
  const id = Number(raw)
  if (raw === undefined || raw === null || raw === '' || !Number.isSafeInteger(id) || id <= 0) {
    jobId.value = null
    resetJob()
    return
  }
  jobId.value = id
  load()
}, { immediate: true })

const openReview = row => {
  if (!currentJobCanWrite.value) return
  reviewForm.value = { category: row.category, case_key: row.cases?.[0] || '', signature: row.signature, note: '' }
  dialogVisible.value = true
}
const saveReview = async () => {
  const isCurrent = loadedScope
  const id = Number(jobId.value)
  if (!currentJobCanWrite.value || !isCurrent?.() || saving.value) return
  const payload = { ...reviewForm.value }
  saving.value = true
  try {
    await api.post(`/executions/jobs/${id}/failure-review/`, payload)
    if (!isCurrent()) return
    dialogVisible.value = false
    ElMessage.success(message('execution.failureReview.saved', 'Feedback saved.'))
  } catch (error) {
    if (isCurrent()) ElMessage.error(error.response?.data?.detail || message('execution.failureReview.saveFailed', 'Unable to save feedback.'))
  } finally {
    if (isCurrent()) saving.value = false
  }
}
onBeforeUnmount(() => { disposed = true; resetJob() })
</script>

<style scoped>
.failure-review { padding: 24px; }
.review-message { margin-bottom: 16px; }
.page-header { display: flex; justify-content: space-between; margin-bottom: 18px; }
.page-header h1 { margin: 0; font-size: 24px; }
.page-header p { color: var(--el-text-color-secondary); }
</style>
