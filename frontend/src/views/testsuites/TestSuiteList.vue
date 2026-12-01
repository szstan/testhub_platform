<template>
  <div class="page-container">
    <div class="page-header">
      <h1 class="page-title">{{ $t('testSuite.title') }}</h1>
      <div class="header-actions">
        <el-button :icon="Refresh" @click="fetchSuites" :loading="loading">
          {{ $t('testSuite.refresh') }}
        </el-button>
        <el-button type="primary" :icon="Plus" @click="openCreateDialog" :disabled="writableProjects.length === 0">
          {{ $t('testSuite.newSuite') }}
        </el-button>
      </div>
    </div>

    <div class="card-container">
      <div class="filter-bar">
        <el-row :gutter="16">
          <el-col :xs="24" :sm="10" :md="7">
            <el-input
              v-model="searchText"
              clearable
              :placeholder="$t('testSuite.searchPlaceholder')"
              @keyup.enter="applyFilters"
              @clear="applyFilters"
            >
              <template #prefix>
                <el-icon><Search /></el-icon>
              </template>
            </el-input>
          </el-col>
          <el-col :xs="24" :sm="10" :md="7">
            <el-select
              v-model="projectFilter"
              clearable
              filterable
              :placeholder="$t('testSuite.projectFilter')"
              @change="applyFilters"
            >
              <el-option
                v-for="project in projects"
                :key="project.id"
                :label="project.name"
                :value="project.id"
              />
            </el-select>
          </el-col>
        </el-row>
      </div>

      <el-alert
        v-if="projects.length === 0 && !projectsLoading"
        :title="$t('testSuite.noProjects')"
        type="info"
        :closable="false"
        show-icon
      />

      <el-table v-else :data="suites" v-loading="loading" row-key="id" style="width: 100%">
        <el-table-column prop="name" :label="$t('testSuite.name')" min-width="220" show-overflow-tooltip />
        <el-table-column :label="$t('testSuite.project')" min-width="160">
          <template #default="{ row }">
            {{ row.project?.name || '-' }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('testSuite.description')" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">
            {{ row.description || '-' }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('testSuite.cases')" width="100" align="center">
          <template #default="{ row }">
            <el-tag type="info">{{ row.test_case_count ?? row.testcases?.length ?? 0 }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('testSuite.author')" width="130">
          <template #default="{ row }">
            {{ row.author?.username || '-' }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('testSuite.updatedAt')" width="180">
          <template #default="{ row }">
            {{ formatDate(row.updated_at) }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('testSuite.actions')" width="310" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.project?.can_write" link type="primary" :icon="Plus" @click="$router.push({ name: 'Executions', query: { suite_id: String(row.id) } })">
              {{ suiteMessage('testSuite.createPlan', 'Create plan from suite') }}
            </el-button>
            <el-button v-if="row.project?.can_write" link type="primary" :icon="List" @click="openCasesDialog(row)">
              {{ $t('testSuite.manageCases') }}
            </el-button>
            <el-button v-if="row.project?.can_write" link :icon="Edit" @click="openEditDialog(row)">
              {{ $t('common.edit') }}
            </el-button>
            <el-button v-if="row.project?.can_write" link type="danger" :icon="Delete" @click="deleteSuite(row)">
              {{ $t('common.delete') }}
            </el-button>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty :description="$t('testSuite.empty')" />
        </template>
      </el-table>

      <div v-if="total > pageSize" class="pagination-container">
        <el-pagination
          v-model:current-page="currentPage"
          :page-size="pageSize"
          :total="total"
          layout="total, prev, pager, next"
          @current-change="fetchSuites"
        />
      </div>
    </div>

    <el-dialog
      v-model="suiteDialogVisible"
      :title="editingSuite ? $t('testSuite.editTitle') : $t('testSuite.createTitle')"
      width="620px"
      :close-on-click-modal="false"
      destroy-on-close
    >
      <el-form ref="suiteFormRef" :model="suiteForm" :rules="suiteRules" label-width="100px">
        <el-form-item :label="$t('testSuite.project')" prop="project_id">
          <el-select v-model="suiteForm.project_id" filterable :placeholder="$t('testSuite.selectProject')" :disabled="Boolean(editingSuite)" @change="onFormProjectChange">
            <el-option v-for="project in writableProjects" :key="project.id" :label="project.name" :value="project.id" />

          </el-select>
        </el-form-item>
        <el-form-item :label="$t('testSuite.name')" prop="name">
          <el-input v-model="suiteForm.name" :placeholder="$t('testSuite.namePlaceholder')" maxlength="200" show-word-limit />
        </el-form-item>
        <el-form-item :label="$t('testSuite.description')" prop="description">
          <el-input v-model="suiteForm.description" type="textarea" :rows="3" :placeholder="$t('testSuite.descriptionPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('testSuite.cases')">
          <el-select
            v-model="suiteForm.test_case_ids"
            multiple
            filterable
            clearable
            collapse-tags
            collapse-tags-tooltip
            :loading="casesLoading"
            :placeholder="$t('testSuite.casesPlaceholder')"
            @focus="loadFormCases"
          >
            <el-option v-for="testCase in formCases" :key="testCase.id" :label="testCase.title" :value="testCase.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="suiteDialogVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="submitting" :disabled="casesLoading" @click="submitSuite">
          {{ editingSuite ? $t('common.update') : $t('common.create') }}
        </el-button>
      </template>
    </el-dialog>

    <el-dialog
      v-model="casesDialogVisible"
      :title="$t('testSuite.manageCases')"
      width="720px"
      :close-on-click-modal="false"
      destroy-on-close
    >
      <el-form label-width="100px">
        <el-form-item :label="$t('testSuite.cases')">
          <el-select
            v-model="selectedCaseIds"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            :loading="casesLoading"
            :placeholder="$t('testSuite.casesPlaceholder')"
          >
            <el-option v-for="testCase in caseOptions" :key="testCase.id" :label="testCase.title" :value="testCase.id" />
          </el-select>
        </el-form-item>
      </el-form>
      <el-alert :title="$t('testSuite.orderHint')" type="info" :closable="false" show-icon />
      <template #footer>
        <el-button @click="casesDialogVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" :loading="savingCases" :disabled="casesLoading" :icon="Sort" @click="saveCases">
          {{ $t('common.save') }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, Edit, List, Plus, Refresh, Search, Sort } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import api from '@/utils/api'
import { fetchAllApiPages } from '@/utils/api-test-case-pagination.mjs'
import {
  addTestSuiteCases,
  createTestSuite,
  deleteTestSuite,
  listTestSuiteCases,
  listTestSuites,
  removeTestSuiteCase,
  reorderTestSuiteCases,
  updateTestSuite
} from '@/api/test-suites'

const { t } = useI18n()
const loading = ref(false)
const projectsLoading = ref(false)
const casesLoading = ref(false)
const submitting = ref(false)
const savingCases = ref(false)
const suiteDialogVisible = ref(false)
const casesDialogVisible = ref(false)
const editingSuite = ref(null)
const selectedSuite = ref(null)
const suiteFormRef = ref()
const projects = ref([])
const suites = ref([])
const formCases = ref([])
const caseOptions = ref([])
const selectedCaseIds = ref([])
const currentCaseIds = ref([])
const searchText = ref('')
const projectFilter = ref('')
const currentPage = ref(1)
const pageSize = 20
const total = ref(0)
const writableProjects = computed(() => projects.value.filter(project => project.can_write))

const suiteForm = reactive({
  project_id: '',
  name: '',
  description: '',
  test_case_ids: []
})

const suiteRules = computed(() => ({
  project_id: [{ required: true, message: t('testSuite.selectProject'), trigger: 'change' }],
  name: [{ required: true, message: t('testSuite.nameRequired'), trigger: 'blur' }]
}))

const unwrapResults = (data) => data?.results ?? data ?? []

const fetchProjects = async () => {
  projectsLoading.value = true
  try {
    projects.value = await fetchAllApiPages(api.get, '/projects/', { ordering: 'id' })
  } catch (error) {
    ElMessage.error(t('testSuite.loadProjectsFailed'))
  } finally {
    projectsLoading.value = false
  }
}

const fetchSuites = async () => {
  loading.value = true
  try {
    const response = await listTestSuites({
      page: currentPage.value,
      page_size: pageSize,
      search: searchText.value || undefined,
      project: projectFilter.value || undefined
    })
    suites.value = unwrapResults(response.data)
    total.value = response.data?.count ?? suites.value.length
  } catch (error) {
    if (error.response?.status === 404 && currentPage.value > 1) {
      currentPage.value = 1
      await fetchSuites()
      return
    }
    suites.value = []
    total.value = 0
    ElMessage.error(t('testSuite.loadFailed'))
  } finally {
    loading.value = false
  }
}

const applyFilters = () => {
  currentPage.value = 1
  return fetchSuites()
}

let casesRequest = 0

const loadCasesForProject = async (projectId, target) => {
  const request = ++casesRequest
  target.value = []
  if (!projectId) {
    casesLoading.value = false
    return
  }
  casesLoading.value = true
  try {
    const rows = await fetchAllApiPages(api.get, '/testcases/', {
      project: projectId, ordering: 'title,id'
    })
    if (request === casesRequest) target.value = rows
  } catch {
    if (request === casesRequest) ElMessage.error(t('testSuite.loadCasesFailed'))
  } finally {
    if (request === casesRequest) casesLoading.value = false
  }
}

const loadFormCases = () => loadCasesForProject(suiteForm.project_id, formCases)
const onFormProjectChange = () => {
  suiteForm.test_case_ids = []
  return loadFormCases()
}

const resetSuiteForm = () => {
  casesRequest += 1
  casesLoading.value = false
  suiteForm.project_id = ''
  suiteForm.name = ''
  suiteForm.description = ''
  suiteForm.test_case_ids = []
  formCases.value = []
  editingSuite.value = null
  suiteFormRef.value?.clearValidate()
}

const openCreateDialog = async () => {
  resetSuiteForm()
  suiteDialogVisible.value = true
  if (projects.value.length === 0) await fetchProjects()
  if (!suiteForm.project_id && writableProjects.value.length > 0) {
    suiteForm.project_id = writableProjects.value[0].id
    await loadFormCases()
  }
}

const openEditDialog = async (suite) => {
  editingSuite.value = suite
  suiteForm.project_id = suite.project?.id || suite.project_id
  suiteForm.name = suite.name
  suiteForm.description = suite.description || ''
  suiteForm.test_case_ids = (suite.suite_cases || suite.testcases || [])
    .map(item => Number(item.testcase_id ?? item.id))
    .filter(Number.isInteger)
  suiteDialogVisible.value = true
  await loadFormCases()
}

const submitSuite = async () => {
  if (!suiteFormRef.value || casesLoading.value) return
  try {
    await suiteFormRef.value.validate()
  } catch (error) {
    return
  }

  submitting.value = true
  try {
    const payload = {
      project_id: Number(suiteForm.project_id),
      name: suiteForm.name.trim(),
      description: suiteForm.description.trim(),
      test_case_ids: suiteForm.test_case_ids.map(Number)
    }
    if (editingSuite.value) {
      await updateTestSuite(editingSuite.value.id, payload)
      ElMessage.success(t('testSuite.updateSuccess'))
    } else {
      await createTestSuite(payload)
      ElMessage.success(t('testSuite.createSuccess'))
    }
    suiteDialogVisible.value = false
    resetSuiteForm()
    await fetchSuites()
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || t('testSuite.saveFailed'))
  } finally {
    submitting.value = false
  }
}

const openCasesDialog = async (suite) => {
  const request = ++casesRequest
  selectedSuite.value = suite
  caseOptions.value = []
  currentCaseIds.value = []
  selectedCaseIds.value = []
  casesDialogVisible.value = true
  casesLoading.value = true
  try {
    const [options, suiteCaseResponse] = await Promise.all([
      fetchAllApiPages(api.get, '/testcases/', {
        project: suite.project?.id || suite.project_id, ordering: 'title,id'
      }),
      listTestSuiteCases(suite.id)
    ])
    if (request !== casesRequest) return
    caseOptions.value = options
    const rows = unwrapResults(suiteCaseResponse.data)
    currentCaseIds.value = rows.map(row => Number(row.testcase_id)).filter(Number.isInteger)
    selectedCaseIds.value = [...currentCaseIds.value]
  } catch {
    if (request === casesRequest) {
      ElMessage.error(t('testSuite.loadCasesFailed'))
      casesDialogVisible.value = false
    }
  } finally {
    if (request === casesRequest) casesLoading.value = false
  }
}

const saveCases = async () => {
  if (!selectedSuite.value || casesLoading.value) return
  const desiredIds = selectedCaseIds.value.map(Number)
  const currentIds = currentCaseIds.value.map(Number)
  const additions = desiredIds.filter(id => !currentIds.includes(id))
  const removals = currentIds.filter(id => !desiredIds.includes(id))
  savingCases.value = true
  try {
    if (additions.length > 0) await addTestSuiteCases(selectedSuite.value.id, additions)
    await Promise.all(removals.map(id => removeTestSuiteCase(selectedSuite.value.id, id)))
    await reorderTestSuiteCases(
      selectedSuite.value.id,
      desiredIds.map((testCaseId, order) => ({ test_case_id: testCaseId, order }))
    )
    ElMessage.success(t('testSuite.casesSaved'))
    casesDialogVisible.value = false
    await fetchSuites()
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || t('testSuite.saveCasesFailed'))
  } finally {
    savingCases.value = false
  }
}

const deleteSuite = async (suite) => {
  try {
    await ElMessageBox.confirm(t('testSuite.deleteConfirm'), t('common.warning'), {
      confirmButtonText: t('common.confirm'),
      cancelButtonText: t('common.cancel'),
      type: 'warning'
    })
    await deleteTestSuite(suite.id)
    ElMessage.success(t('testSuite.deleteSuccess'))
    await fetchSuites()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(t('testSuite.deleteFailed'))
    }
  }
}

const suiteMessage = (key, fallback) => {
  const translated = t(key)
  return translated === key ? fallback : translated
}

const formatDate = (value) => value ? dayjs(value).format('YYYY-MM-DD HH:mm') : '-'

onMounted(async () => {
  await fetchProjects()
  await fetchSuites()
})
</script>

<style scoped>
.header-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}

.filter-bar {
  margin-bottom: 18px;
}

.filter-bar .el-select,
.suite-dialog .el-select {
  width: 100%;
}

.el-form-item .el-select {
  width: 100%;
}

.pagination-container {
  display: flex;
  justify-content: flex-end;
  margin-top: 18px;
}

@media (max-width: 768px) {
  .page-header,
  .header-actions {
    align-items: stretch;
    flex-direction: column;
  }
}
</style>
