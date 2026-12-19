<template>
  <div class="page-container">
    <div class="page-header">
      <h1 class="page-title">{{ $t('testcase.edit') }}</h1>
    </div>

    <div class="card-container" v-if="!loading && canWrite">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="100px">
        <el-form-item :label="$t('testcase.caseTitle')" prop="title">
          <el-input v-model="form.title" :placeholder="$t('testcase.caseTitlePlaceholder')" />
        </el-form-item>

        <el-form-item :label="$t('testcase.caseDescription')" prop="description">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="4"
            :placeholder="$t('testcase.caseDescriptionPlaceholder')"
          />
        </el-form-item>

        <el-row :gutter="20">
          <el-col :span="8">
            <el-form-item :label="$t('testcase.project')" prop="project_id">
              <el-select
                v-model="form.project_id"
                :placeholder="$t('testcase.selectProject')"
                clearable
                filterable
                @change="onProjectChange"
              >
                <el-option
                  v-for="project in projects"
                  :key="project.id"
                  :label="project.name"
                  :value="project.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('testcase.priority')" prop="priority">
              <el-select v-model="form.priority" :placeholder="$t('testcase.selectPriority')">
                <el-option :label="$t('testcase.low')" value="low" />
                <el-option :label="$t('testcase.medium')" value="medium" />
                <el-option :label="$t('testcase.high')" value="high" />
                <el-option :label="$t('testcase.critical')" value="critical" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('testcase.testType')" prop="test_type">
              <el-select v-model="form.test_type" :placeholder="$t('testcase.selectTestType')">
                <el-option :label="$t('testcase.functional')" value="functional" />
                <el-option :label="$t('testcase.integration')" value="integration" />
                <el-option :label="$t('testcase.api')" value="api" />
                <el-option :label="$t('testcase.ui')" value="ui" />
                <el-option :label="$t('testcase.performance')" value="performance" />
                <el-option :label="$t('testcase.security')" value="security" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="20">
          <el-col :span="24">
            <el-form-item :label="$t('testcase.relatedVersions')">
              <el-select
                v-model="form.version_ids"
                :placeholder="$t('testcase.selectVersions')"
                multiple
                clearable
                filterable
                @change="onVersionChange"
              >
                <el-option
                  v-for="version in projectVersions"
                  :key="version.id"
                  :label="version.name + (version.is_baseline ? ' (' + $t('testcase.baseline') + ')' : '')"
                  :value="version.id"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item :label="$t('testcase.preconditions')" prop="preconditions">
          <el-input
            v-model="form.preconditions"
            type="textarea"
            :rows="3"
            :placeholder="$t('testcase.preconditionsPlaceholder')"
          />
        </el-form-item>

        <el-form-item :label="$t('testcase.steps')" prop="steps">
          <el-input
            v-model="form.steps"
            type="textarea"
            :rows="6"
            maxlength="1000"
            show-word-limit
            :placeholder="$t('testcase.stepsPlaceholder')"
          />
        </el-form-item>

        <el-form-item :label="$t('testcase.expectedResult')" prop="expected_result">
          <el-input
            v-model="form.expected_result"
            type="textarea"
            :rows="3"
            :placeholder="$t('testcase.expectedResultPlaceholder')"
          />
        </el-form-item>

        <el-form-item>
          <el-button type="primary" @click="handleSubmit" :loading="submitting">
            {{ $t('testcase.saveChanges') }}
          </el-button>
          <el-button @click="$router.back()">{{ $t('common.cancel') }}</el-button>
        </el-form-item>
      </el-form>
    </div>

    <div v-else-if="!loading" class="card-container readonly-notice">
      <el-alert :title="$t('testcase.readOnlyProject')" type="info" :closable="false" show-icon />
      <el-button type="primary" @click="viewDetails">{{ $t('testcase.viewDetails') }}</el-button>
    </div>

    <div class="card-container" v-else>
      <el-skeleton :rows="10" animated />
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, onBeforeUnmount, computed, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import api from '@/utils/api'
import { useUserStore } from '@/stores/user'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const userStore = useUserStore()
const formRef = ref()
const loading = ref(true)
const submitting = ref(false)
const canWrite = ref(null)
const projects = ref([])
const projectVersions = ref([])

const emptyForm = () => ({
  title: '',
  description: '',
  project_id: null,
  priority: 'medium',
  test_type: 'functional',
  preconditions: '',
  steps: '',
  expected_result: '',
  version_ids: []
})
const form = reactive(emptyForm())
const loadedCaseId = ref(null)
let disposed = false
let caseSequence = 0
let projectsSequence = 0
let versionsSequence = 0
let loadedScope = null
const routeCaseId = () => String(route.params.id || '')
const captureSession = () => {
  const actorId = userStore.user?.id
  const generation = userStore.getSessionGeneration()
  return () => !disposed && actorId != null && userStore.user?.is_active !== false &&
    actorId === userStore.user?.id && generation === userStore.getSessionGeneration()
}
const clearCase = () => {
  loadedScope = null
  loadedCaseId.value = null
  canWrite.value = null
  submitting.value = false
  loading.value = true
  versionsSequence += 1
  projectVersions.value = []
  Object.assign(form, emptyForm())
  formRef.value?.clearValidate?.()
}

const rules = {
  title: [
    { required: true, message: computed(() => t('testcase.titleRequired')), trigger: 'blur' },
    { min: 5, max: 500, message: computed(() => t('testcase.titleLength')), trigger: 'blur' }
  ],
  expected_result: [
    { required: true, message: computed(() => t('testcase.expectedResultRequired')), trigger: 'blur' }
  ],
  steps: [
    { max: 1000, message: computed(() => t('testcase.stepsMaxLength')), trigger: 'blur' }
  ]
}

// These fields are plain text. Preserve literal markup and actual newlines.

const fetchProjects = async () => {
  const sessionIsCurrent = captureSession()
  const sequence = ++projectsSequence
  if (!sessionIsCurrent()) return
  try {
    const response = await api.get('/projects/all/')
    if (sessionIsCurrent() && sequence === projectsSequence) {
      const rows = Array.isArray(response.data) ? response.data : response.data?.results || []
      projects.value = rows.filter(project => project.can_write === true)
    }
  } catch (error) {
    if (sessionIsCurrent() && sequence === projectsSequence) ElMessage.error(t('testcase.fetchProjectsFailed'))
  }
}

const fetchProjectVersions = async (projectId) => {
  const sequence = ++versionsSequence
  const caseIsCurrent = loadedScope
  projectVersions.value = []
  if (!projectId || !caseIsCurrent?.()) return
  const isCurrent = () => caseIsCurrent() && sequence === versionsSequence &&
    String(form.project_id) === String(projectId)
  try {
    const response = await api.get(`/versions/projects/${projectId}/versions/`)
    if (isCurrent()) projectVersions.value = response.data || []
  } catch (error) {
    if (!isCurrent()) return
    console.error(t('testcase.fetchVersionsFailed'), error)
    ElMessage.error(t('testcase.fetchVersionsFailed'))
  }
}

const onProjectChange = (projectId) => {
  form.version_ids = []
  return fetchProjectVersions(projectId)
}

const onVersionChange = () => {
  // Version change handling logic if needed
}

const fetchTestCase = async () => {
  const id = routeCaseId()
  const sequence = ++caseSequence
  const sessionIsCurrent = captureSession()
  const isCurrent = () => sessionIsCurrent() && sequence === caseSequence && routeCaseId() === id
  clearCase()
  if (!id || !sessionIsCurrent()) { loading.value = false; return }
  try {
    const response = await api.get(`/testcases/${id}/`)
    if (!isCurrent()) return
    const testcase = response.data
    if (String(testcase.id) !== id) throw new Error('Unexpected testcase response')
    loadedCaseId.value = id
    loadedScope = isCurrent
    canWrite.value = testcase.project?.can_write === true
    if (!canWrite.value) return

    Object.assign(form, {
      title: testcase.title,
      description: testcase.description,
      project_id: testcase.project?.id || null,
      priority: testcase.priority,
      test_type: testcase.test_type,
      preconditions: testcase.preconditions || '',
      expected_result: testcase.expected_result || '',
      steps: testcase.steps || '',
      version_ids: testcase.versions ? testcase.versions.map(v => v.id) : []
    })
    if (form.project_id) await fetchProjectVersions(form.project_id)
  } catch (error) {
    if (!isCurrent()) return
    ElMessage.error(t('testcase.fetchDetailFailed'))
    router.back()
  } finally {
    if (isCurrent()) loading.value = false
  }
}

const viewDetails = () => {
  if (loadedScope?.() && loadedCaseId.value) router.push(`/ai-generation/testcases/${loadedCaseId.value}`)
}

const handleSubmit = async () => {
  const id = loadedCaseId.value
  const isCurrent = loadedScope
  if (submitting.value || canWrite.value !== true || !formRef.value || !id || !isCurrent?.()) return
  submitting.value = true
  try {
    await formRef.value.validate(async (valid) => {
      if (!valid || !isCurrent() || loadedCaseId.value !== id || canWrite.value !== true) return
      const submitData = { ...form, version_ids: [...form.version_ids] }
      try {
        await api.put(`/testcases/${id}/`, submitData)
        if (!isCurrent()) return
        ElMessage.success(t('testcase.updateSuccess'))
        router.push(`/ai-generation/testcases/${id}`)
      } catch (error) {
        if (!isCurrent()) return
        ElMessage.error(t('testcase.updateFailed'))
        console.error('Submit error:', error)
      }
    })
  } catch {
    // Invalid fields are displayed by the form; no request was sent.
  } finally {
    if (isCurrent()) submitting.value = false
  }
}

const reloadCase = () => Promise.all([fetchProjects(), fetchTestCase()])
watch([routeCaseId, () => userStore.user?.id, () => userStore.getSessionGeneration()], () => {
  projects.value = []
  reloadCase()
}, { flush: 'sync' })
onMounted(reloadCase)
onBeforeUnmount(() => {
  disposed = true
  caseSequence += 1
  projectsSequence += 1
  versionsSequence += 1
  loadedScope = null
})
</script>