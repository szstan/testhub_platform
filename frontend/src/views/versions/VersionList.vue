<template>
  <div class="page-container">
    <div class="page-header">
      <h1 class="page-title">{{ $t('version.title') }}</h1>
      <div class="header-actions">
        <el-button
          v-if="selectedVersions.length > 0 && selectedVersions.every(isVersionWritable)"
          type="danger"
          @click="batchDeleteVersions"
          :disabled="isDeleting">
          <el-icon><Delete /></el-icon>
          {{ $t('version.batchDelete') }} ({{ selectedVersions.length }})
        </el-button>
        <el-button v-if="writableProjects.length > 0" type="primary" @click="createVersion">
          <el-icon><Plus /></el-icon>
          {{ $t('version.newVersion') }}
        </el-button>
      </div>
    </div>

    <div class="card-container">
      <div class="filter-bar">
        <el-row :gutter="20">
          <el-col :span="6">
            <el-input
              v-model="searchText"
              :placeholder="$t('version.searchPlaceholder')"
              clearable
              @input="handleSearch"
            >
              <template #prefix>
                <el-icon><Search /></el-icon>
              </template>
            </el-input>
          </el-col>
          <el-col :span="4">
            <el-select v-model="projectFilter" :placeholder="$t('version.relatedProject')" clearable @change="handleFilter">
              <el-option
                v-for="project in projects"
                :key="project.id"
                :label="project.name"
                :value="project.id"
              />
            </el-select>
          </el-col>
          <el-col :span="3">
            <el-select v-model="baselineFilter" :placeholder="$t('version.versionType')" clearable @change="handleFilter">
              <el-option :label="$t('version.baselineVersion')" :value="true" />
              <el-option :label="$t('version.normalVersion')" :value="false" />
            </el-select>
          </el-col>
        </el-row>
      </div>
      
      <el-table
        :data="versions"
        v-loading="loading"
        style="width: 100%"
        @selection-change="handleSelectionChange">
        <el-table-column type="selection" width="55" :selectable="isVersionWritable" />
        <el-table-column type="index" :label="$t('version.serialNumber')" width="80" :index="getSerialNumber" />
        <el-table-column prop="name" :label="$t('version.versionName')" min-width="100">
          <template #default="{ row }">
            <div class="version-name">
              <span>{{ row.name }}</span>
              <el-tag v-if="row.is_baseline" type="warning" size="small" class="baseline-tag">{{ $t('version.baseline') }}</el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column prop="projects" :label="$t('version.relatedProject')" width="300">
          <template #default="{ row }">
            <div v-if="row.projects && row.projects.length > 0" class="project-tags">
              <el-tag
                v-for="project in row.projects.slice(0, 2)"
                :key="project.id"
                size="small"
                type="primary"
                class="project-tag"
              >
                {{ project.name }}
              </el-tag>
              <el-tooltip v-if="row.projects.length > 2" :content="getProjectsTooltip(row.projects)">
                <el-tag size="small" type="info" class="project-tag">
                  +{{ row.projects.length - 2 }}
                </el-tag>
              </el-tooltip>
            </div>
            <span v-else class="no-project">{{ $t('version.noProject') }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="description" :label="$t('version.description')" min-width="200" show-overflow-tooltip />
        <el-table-column prop="testcases_count" :label="$t('version.testCaseCount')" width="100">
          <template #default="{ row }">
            <el-tag type="info" size="small">{{ row.testcases_count }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="created_by.username" :label="$t('version.creator')" width="120" />
        <el-table-column prop="created_at" :label="$t('version.createdAt')" width="180">
          <template #default="{ row }">
            {{ formatDate(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('project.actions')" width="150" fixed="right">
          <template #default="{ row }">
            <template v-if="isVersionWritable(row)">
              <el-button size="small" @click="editVersion(row)">{{ $t('common.edit') }}</el-button>
              <el-button size="small" type="danger" @click="deleteVersion(row)">{{ $t('common.delete') }}</el-button>
            </template>
            <span v-else>{{ $t('project.readOnly') }}</span>
          </template>
        </el-table-column>
      </el-table>
      
      <div class="pagination-container">
        <el-pagination
          v-model:current-page="currentPage"
          :page-size="pageSize"
          :total="total"
          layout="total, prev, pager, next"
          @current-change="handlePageChange"
        />
      </div>
    </div>
    
    <!-- 版本表单对话框 -->
    <el-dialog
      v-model="versionDialogVisible"
      :title="isEdit ? $t('version.editVersion') : $t('version.newVersion')"
      width="600px"
      :close-on-click-modal="false"
    >
      <el-form :model="versionForm" :rules="versionRules" ref="versionFormRef" :disabled="saving" label-width="120px">
        <el-form-item :label="$t('version.versionName')" prop="name">
          <el-input v-model="versionForm.name" :placeholder="$t('version.versionNamePlaceholder')" />
        </el-form-item>

        <el-form-item :label="$t('version.relatedProject')" prop="project_ids">
          <el-select
            v-model="versionForm.project_ids"
            :placeholder="$t('version.selectProjects')"
            multiple
            style="width: 100%"
          >
            <el-option
              v-for="project in writableProjects"
              :key="project.id"
              :label="project.name"
              :value="project.id"
            />
          </el-select>
        </el-form-item>

        <el-form-item :label="$t('version.versionDescription')">
          <el-input
            v-model="versionForm.description"
            type="textarea"
            :rows="3"
            :placeholder="$t('version.versionDescriptionPlaceholder')"
          />
        </el-form-item>

        <el-form-item>
          <el-checkbox v-model="versionForm.is_baseline">{{ $t('version.setAsBaseline') }}</el-checkbox>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="versionDialogVisible = false">{{ $t('common.cancel') }}</el-button>
        <el-button type="primary" @click="saveVersion" :loading="saving">{{ $t('common.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, onBeforeUnmount, computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Search, Delete } from '@element-plus/icons-vue'
import api from '@/utils/api'
import dayjs from 'dayjs'

const { t } = useI18n()
const loading = ref(false)
const versions = ref([])
const projects = ref([])
const writableProjects = computed(() => projects.value.filter(project => project?.can_write === true))
const currentPage = ref(1)
const pageSize = ref(20)
const total = ref(0)
const searchText = ref('')
const projectFilter = ref('')
const baselineFilter = ref('')
const selectedVersions = ref([])
const isDeleting = ref(false)

const versionDialogVisible = ref(false)
const versionFormRef = ref()
const saving = ref(false)
const isEdit = ref(false)
const editingVersionId = ref(null)
let disposed = false
let dialogGeneration = 0
let saveSequence = 0
let listRequest = 0
const changeDialogSession = () => {
  dialogGeneration += 1
  saveSequence += 1
  saving.value = false
}
watch(versionDialogVisible, changeDialogSession, { flush: 'sync' })

const versionForm = reactive({
  name: '',
  description: '',
  project_ids: [],
  is_baseline: false
})

const versionRules = {
  name: [{ required: true, message: computed(() => t('version.versionNameRequired')), trigger: 'blur' }],
  project_ids: [{ required: true, message: computed(() => t('version.projectRequired')), trigger: 'change' }]
}

const hasWritableProjectIds = ids => {
  if (!Array.isArray(ids) || ids.length === 0) return false
  const writableIds = new Set(writableProjects.value.map(project => String(project.id)))
  return ids.every(id => writableIds.has(String(id)))
}

const isVersionWritable = version => (
  version?.can_write === true
  && Array.isArray(version.projects)
  && version.projects.length > 0
  && hasWritableProjectIds(version.projects.map(project => project.id))
)

const fetchVersions = async ({ excludeIds = [] } = {}) => {
  if (disposed) return
  const request = ++listRequest
  const excludedIds = new Set(excludeIds.map(id => String(id)))
  if (excludedIds.size > 0) {
    versions.value = versions.value.filter(version => !excludedIds.has(String(version.id)))
  }

  loading.value = true
  let page = Math.max(1, currentPage.value)
  try {
    while (page >= 1) {
      let response
      try {
        const params = {
          page,
          search: searchText.value,
          projects: projectFilter.value,
          is_baseline: baselineFilter.value
        }
        response = await api.get('/versions/', { params })
        if (disposed || request !== listRequest) return
      } catch (error) {
        if (disposed || request !== listRequest) return
        if (error.response?.status === 404 && page > 1) {
          page -= 1
          currentPage.value = page
          continue
        }
        throw error
      }

      const results = Array.isArray(response.data?.results) ? response.data.results : []
      const count = Number.isFinite(Number(response.data?.count)) ? Number(response.data.count) : results.length
      const lastPage = Math.max(1, Math.ceil(count / pageSize.value))
      if (page > lastPage) {
        page = lastPage
        currentPage.value = page
        continue
      }

      const currentResults = results.filter(version => !excludedIds.has(String(version.id)))
      if (page > 1 && currentResults.length === 0 && (count > 0 || results.length > 0)) {
        page -= 1
        currentPage.value = page
        continue
      }

      versions.value = currentResults
      total.value = count
      currentPage.value = page
      selectedVersions.value = selectedVersions.value.filter(isVersionWritable)
      return
    }
  } catch (error) {
    if (!disposed && request === listRequest) ElMessage.error(t('version.fetchListFailed'))
  } finally {
    if (!disposed && request === listRequest) loading.value = false
  }
}

const fetchProjects = async () => {
  try {
    const response = await api.get('/projects/all/')
    projects.value = response.data.results || response.data || []
  } catch (error) {
    ElMessage.error(t('version.fetchProjectsFailed'))
  }
}

const handleSearch = () => {
  currentPage.value = 1
  fetchVersions()
}

const handleFilter = () => {
  currentPage.value = 1
  fetchVersions()
}

const handlePageChange = () => {
  fetchVersions()
}

const createVersion = () => {
  if (disposed || writableProjects.value.length === 0) return false
  changeDialogSession()
  isEdit.value = false
  resetVersionForm()
  versionDialogVisible.value = true
  return true
}

const editVersion = (version) => {
  if (disposed || !isVersionWritable(version)) return false
  changeDialogSession()
  isEdit.value = true
  editingVersionId.value = version.id
  
  versionForm.name = version.name
  versionForm.description = version.description
  versionForm.project_ids = version.projects.map(p => p.id)
  versionForm.is_baseline = version.is_baseline
  
  versionDialogVisible.value = true
  return true
}

const saveVersion = async () => {
  if (disposed || saving.value || !versionDialogVisible.value || !versionFormRef.value || !hasWritableProjectIds(versionForm.project_ids)) return false
  if (isEdit.value && !isVersionWritable(versions.value.find(version => version.id === editingVersionId.value))) return false
  const generation = dialogGeneration
  const request = ++saveSequence
  const editing = isEdit.value
  const targetId = editingVersionId.value
  const payload = { ...versionForm, project_ids: [...versionForm.project_ids] }
  const snapshot = JSON.stringify(payload)
  const isCurrent = () => !disposed && generation === dialogGeneration && request === saveSequence && versionDialogVisible.value
  saving.value = true
  try {
    let valid
    try { valid = await versionFormRef.value.validate() } catch { return false }
    if (valid === false || !isCurrent() || JSON.stringify(versionForm) !== snapshot || !hasWritableProjectIds(payload.project_ids)) return false
    if (editing) await api.put(`/versions/${targetId}/`, payload)
    else await api.post('/versions/', payload)
    if (!isCurrent() || JSON.stringify(versionForm) !== snapshot) {
      if (!disposed) void fetchVersions()
      return false
    }
    ElMessage.success(t(editing ? 'version.updateSuccess' : 'version.createSuccess'))
    versionDialogVisible.value = false
    await fetchVersions()
    return true
  } catch (error) {
    if (isCurrent()) {
      const errors = error.response?.data ? Object.values(error.response.data).flat() : []
      ElMessage.error(errors[0] || t('version.saveFailed'))
    }
    return false
  } finally {
    if (isCurrent()) saving.value = false
  }
}

const deleteVersion = async (version) => {
  if (!isVersionWritable(version)) return false
  try {
    await ElMessageBox.confirm(t('version.deleteConfirm'), t('common.warning'), {
      confirmButtonText: t('common.confirm'),
      cancelButtonText: t('common.cancel'),
      type: 'warning'
    })

    await api.delete(`/versions/${version.id}/`)
    versions.value = versions.value.filter(row => String(row.id) !== String(version.id))
    total.value = Math.max(0, total.value - 1)
    ElMessage.success(t('version.deleteSuccess'))
    selectedVersions.value = selectedVersions.value.filter(row => String(row.id) !== String(version.id))
    await fetchVersions({ excludeIds: [version.id] })
    return true
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error(t('version.deleteFailed'))
    }
    return false
  }
}

// 处理选择变化
const handleSelectionChange = (selection) => {
  selectedVersions.value = selection.filter(isVersionWritable)
}

// 获取序号
const getSerialNumber = (index) => {
  return (currentPage.value - 1) * pageSize.value + index + 1
}

// 批量删除
const batchDeleteVersions = async () => {
  const selected = [...selectedVersions.value]
  if (selected.length === 0) {
    ElMessage.warning(t('version.selectVersionsFirst'))
    return false
  }
  if (!selected.every(isVersionWritable)) return false

  try {
    await ElMessageBox.confirm(
      t('version.batchDeleteConfirm', { count: selected.length }),
      t('common.warning'),
      {
        confirmButtonText: t('common.confirm'),
        cancelButtonText: t('common.cancel'),
        type: 'warning'
      }
    )

    isDeleting.value = true
    let successCount = 0
    let failCount = 0
    const deletedIds = []

    // 逐个删除选中的版本
    for (const version of selected) {
      try {
        await api.delete(`/versions/${version.id}/`)
        deletedIds.push(version.id)
        successCount++
      } catch (error) {
        console.error(`删除版本 ${version.id} 失败:`, error)
        failCount++
      }
    }

    // 显示删除结果
    if (successCount > 0) {
      ElMessage.success(t('version.batchDeleteSuccess', { successCount }) + (failCount > 0 ? `，${failCount} ${t('common.error')}` : ''))
    } else {
      ElMessage.error(t('version.batchDeleteFailed'))
    }

    selectedVersions.value = []
    if (deletedIds.length > 0) {
      const deletedIdSet = new Set(deletedIds.map(id => String(id)))
      versions.value = versions.value.filter(version => !deletedIdSet.has(String(version.id)))
      total.value = Math.max(0, total.value - deletedIds.length)
      await fetchVersions({ excludeIds: deletedIds })
    }
    return successCount > 0

  } catch (error) {
    if (error !== 'cancel') {
      console.error('批量删除失败:', error)
      ElMessage.error(t('version.batchDeleteFailed') + ': ' + (error.message || t('common.error')))
    }
    return false
  } finally {
    isDeleting.value = false
  }
}

const resetVersionForm = () => {
  versionForm.name = ''
  versionForm.description = ''
  versionForm.project_ids = []
  versionForm.is_baseline = false
  editingVersionId.value = null
}

const formatDate = (dateString) => {
  return dayjs(dateString).format('YYYY-MM-DD HH:mm')
}

const getProjectsTooltip = (projects) => {
  return projects.map(p => p.name).join('、')
}

onBeforeUnmount(() => {
  disposed = true
  listRequest += 1
  changeDialogSession()
})
onMounted(() => {
  fetchProjects()
  fetchVersions()
})
</script>

<style lang="scss" scoped>
.filter-bar {
  margin-bottom: 20px;
}

.pagination-container {
  margin-top: 20px;
  display: flex;
  justify-content: center;
}

.header-actions {
  display: flex;
  gap: 10px;
}

.version-name {
  display: flex;
  align-items: center;
  gap: 8px;
  
  .baseline-tag {
    font-size: 12px;
  }
}

.project-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  
  .project-tag {
    margin: 0;
  }
}

.no-project {
  color: #909399;
  font-size: 12px;
  font-style: italic;
}
</style>