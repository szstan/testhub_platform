<template>
  <div class="page-container">
    <div class="page-header">
      <h1 class="page-title">{{ $t('reviewTemplate.title') }}</h1>
      <div>
        <el-button type="primary" @click="createTemplate" :disabled="projectLoadStatus !== 'loaded' || writableProjects.length === 0">
          <el-icon><Plus /></el-icon>
          {{ $t('reviewTemplate.createTemplate') }}
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="projectLoadStatus === 'loaded' && writableProjects.length === 0"
      class="readonly-notice"
      type="info"
      :closable="false"
      :title="$t('reviewTemplate.readOnlyNoWritableProjects')"
    />

    <div class="filter-bar">
      <el-form :inline="true" :model="filters" class="filter-form">
        <el-form-item :label="$t('reviewTemplate.project')">
          <el-select v-model="filters.project" :placeholder="$t('reviewTemplate.selectProject')" clearable @change="fetchTemplates">
            <el-option
              v-for="project in projects"
              :key="project.id"
              :label="project.name"
              :value="project.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
    </div>

    <div class="templates-grid">
      <el-card
        v-for="template in templates"
        :key="template.id"
        class="template-card"
        shadow="hover"
      >
        <template #header>
          <div class="card-header">
            <span class="template-name">{{ template.name }}</span>
            <el-tag v-if="!canWriteTemplate(template)" size="small" type="info">{{ $t('reviewTemplate.readOnly') }}</el-tag>
            <div class="card-actions">
              <el-button v-if="canWriteTemplate(template)" link type="primary" @click="useTemplate(template)">{{ $t('reviewTemplate.useTemplate') }}</el-button>
              <el-button v-if="canWriteTemplate(template)" link type="warning" @click="editTemplate(template)">{{ $t('reviewTemplate.edit') }}</el-button>
              <el-popconfirm
                v-if="canWriteTemplate(template)"
                :title="$t('reviewTemplate.deleteConfirm')"
                @confirm="deleteTemplate(template.id)"
              >
                <template #reference>
                  <el-button link type="danger">{{ $t('reviewTemplate.delete') }}</el-button>
                </template>
              </el-popconfirm>
            </div>
          </div>
        </template>

        <div class="template-content">
          <div class="template-info">
            <div class="info-item">
              <span class="info-label">{{ $t('reviewTemplate.projectLabel') }}</span>
              <span class="info-value">
                {{ Array.isArray(template.project)
                    ? template.project.map(p => p.name).join(', ')
                    : (template.project?.name || $t('reviewTemplate.noData')) }}
              </span>
            </div>
            <div class="info-item">
              <span class="info-label">{{ $t('reviewTemplate.creatorLabel') }}</span>
              <span class="info-value">{{ template.creator?.username }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">{{ $t('reviewTemplate.createdAtLabel') }}</span>
              <span class="info-value">{{ formatDate(template.created_at) }}</span>
            </div>
          </div>

          <div class="template-description">
            {{ template.description || $t('reviewTemplate.noDescription') }}
          </div>

          <div class="template-checklist">
            <div class="checklist-title">{{ $t('reviewTemplate.checklistTitle') }}</div>
            <ul v-if="template.checklist?.length">
              <li v-for="(item, index) in template.checklist.slice(0, 3)" :key="index">
                {{ item }}
              </li>
              <li v-if="template.checklist.length > 3" class="more-items">
                {{ $t('reviewTemplate.moreItems', { count: template.checklist.length - 3 }) }}
              </li>
            </ul>
            <div v-else class="empty-checklist">{{ $t('reviewTemplate.noChecklist') }}</div>
          </div>

          <div class="template-reviewers">
            <div class="reviewers-title">{{ $t('reviewTemplate.reviewersTitle') }}</div>
            <div class="reviewers-list">
              <el-tag
                v-for="reviewer in template.default_reviewers"
                :key="reviewer.id"
                size="small"
                class="reviewer-tag"
              >
                {{ reviewer.username }}
              </el-tag>
              <span v-if="!template.default_reviewers?.length" class="empty-reviewers">
                {{ $t('reviewTemplate.noReviewers') }}
              </span>
            </div>
          </div>
        </div>
      </el-card>

      <div v-if="!templates.length && !loading" class="empty-templates">
        <el-empty :description="$t('reviewTemplate.noData')" />
      </div>
    </div>

    <!-- 模板表单对话框 -->
    <el-dialog
      v-model="templateDialogVisible"
      :title="isEdit ? $t('reviewTemplate.editTitle') : $t('reviewTemplate.createTitle')"
      width="800px"
      :close-on-click-modal="false"
    >
      <el-form :model="templateForm" :rules="templateRules" ref="templateFormRef" label-width="120px">
        <el-row :gutter="24">
          <el-col :span="12">
            <el-form-item :label="$t('reviewTemplate.templateName')" prop="name">
              <el-input v-model="templateForm.name" :placeholder="$t('reviewTemplate.templateNamePlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('reviewTemplate.associatedProject')" prop="project">
              <el-select
                v-model="templateForm.project"
                multiple
                :placeholder="$t('reviewTemplate.selectProject')"
                @change="onProjectChange"
              >
                <el-option
                  v-for="project in projects"
                  :key="project.id"
                  :label="project.name"
                  :value="project.id"
                  :disabled="project.can_write !== true"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item :label="$t('reviewTemplate.templateDescription')">
          <el-input
            v-model="templateForm.description"
            type="textarea"
            :rows="3"
            :placeholder="$t('reviewTemplate.templateDescriptionPlaceholder')"
          />
        </el-form-item>

        <el-form-item :label="$t('reviewTemplate.checklist')">
          <div class="checklist-editor">
            <div
              v-for="(item, index) in templateForm.checklist"
              :key="index"
              class="checklist-item"
            >
              <el-input
                v-model="templateForm.checklist[index]"
                :placeholder="$t('reviewTemplate.checklistItemPlaceholder')"
              />
              <el-button
                type="danger"
                size="small"
                @click="removeChecklistItem(index)"
                :icon="Delete"
              />
            </div>
            <el-button type="primary" size="small" @click="addChecklistItem">
              <el-icon><Plus /></el-icon>
              {{ $t('reviewTemplate.addChecklistItem') }}
            </el-button>
          </div>
        </el-form-item>

        <el-form-item :label="$t('reviewTemplate.defaultReviewers')">
          <el-select
            v-model="templateForm.default_reviewers"
            multiple
            :placeholder="$t('reviewTemplate.selectDefaultReviewers')"
          >
            <el-option
              v-for="user in projectUsers"
              :key="user.id"
              :label="user.username"
              :value="user.id"
            />
          </el-select>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="templateDialogVisible = false">{{ $t('reviewTemplate.cancel') }}</el-button>
        <el-button type="primary" @click="saveTemplate" :loading="saving">{{ $t('reviewTemplate.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { Plus, Delete } from '@element-plus/icons-vue'
import api from '@/utils/api'
import dayjs from 'dayjs'

const router = useRouter()
const { t } = useI18n()

const templates = ref([])
const projects = ref([])
const writableProjects = computed(() => projects.value.filter(project => project.can_write === true))
const projectLoadStatus = ref('loading')
const projectUsers = ref([])
let reviewerRequestId = 0
const loading = ref(false)
const templateDialogVisible = ref(false)
const templateFormRef = ref()
const saving = ref(false)
const isEdit = ref(false)
const editingTemplateId = ref(null)
const editingTemplateCanWrite = ref(false)

const filters = reactive({
  project: ''
})

const templateForm = reactive({
  name: '',
  description: '',
  project: [],
  checklist: [''],
  default_reviewers: []
})

const templateRules = {
  name: [{ required: true, message: t('reviewTemplate.nameRequired'), trigger: 'blur' }],
  project: [{ required: true, message: t('reviewTemplate.projectRequired'), trigger: 'change' }]
}

const fetchTemplates = async () => {
  loading.value = true
  try {
    const params = {}
    if (filters.project) {
      params.project = filters.project
    }

    const response = await api.get('/reviews/review-templates/', { params })
    templates.value = response.data.results || response.data || []
  } catch (error) {
    ElMessage.error(t('reviewTemplate.fetchListFailed'))
  } finally {
    loading.value = false
  }
}

const fetchProjects = async () => {
  projectLoadStatus.value = 'loading'
  const rows = new Map()
  try {
    for (let page = 1; page <= 1000; page += 1) {
      const response = await api.get('/projects/', { params: { page, page_size: 100 } })
      const data = response?.data
      if (Array.isArray(data)) {
        projects.value = data
        projectLoadStatus.value = 'loaded'
        return
      }
      if (!data || !Array.isArray(data.results)) throw new Error('Invalid paginated project response')

      const previousSize = rows.size
      data.results.forEach(project => rows.set(project?.id ?? `${page}:${rows.size}`, project))
      const count = Number(data.count)
      const hasMore = Boolean(data.next) || (Number.isFinite(count) && rows.size < count)
      if (!hasMore) {
        projects.value = [...rows.values()]
        projectLoadStatus.value = 'loaded'
        return
      }
      if (!data.results.length || rows.size === previousSize) throw new Error('Project pagination did not advance')
    }
    throw new Error('Project pagination limit reached')
  } catch (error) {
    projectLoadStatus.value = 'failed'
    ElMessage.error(t('reviewTemplate.fetchProjectsFailed'))
  }
}

const fetchEligibleReviewers = async (projectIds) => {
  const requestId = ++reviewerRequestId
  const ids = [...new Set((projectIds || []).map(String).filter(Boolean))]
  if (!ids.length) {
    projectUsers.value = []
    return false
  }

  try {
    const response = await api.get('/reviews/reviews/eligible-reviewers/', {
      params: { projects: ids.join(',') }
    })
    if (requestId !== reviewerRequestId) return false
    projectUsers.value = Array.isArray(response.data) ? response.data : response.data?.results || []
    return true
  } catch (error) {
    if (requestId === reviewerRequestId) {
      console.error('Fetch eligible reviewers failed:', error)
      ElMessage.error(t('reviewTemplate.fetchUsersFailed'))
      projectUsers.value = []
    }
    return false
  }
}

const canWriteTemplate = (template) => {
  const templateProjects = Array.isArray(template?.project)
    ? template.project
    : template?.project ? [template.project] : []
  return templateProjects.length > 0 && templateProjects.every(project => project.can_write === true)
}

const createTemplate = () => {
  if (projectLoadStatus.value !== 'loaded' || writableProjects.value.length === 0) return false
  isEdit.value = false
  resetTemplateForm()
  templateDialogVisible.value = true
  return true
}

const editTemplate = async (template) => {
  if (!canWriteTemplate(template)) return false
  isEdit.value = true
  editingTemplateCanWrite.value = true
  editingTemplateId.value = template.id

  templateForm.name = template.name
  templateForm.description = template.description
  templateForm.project = (Array.isArray(template.project) ? template.project : template.project ? [template.project] : [])
    .map(project => project.id)
  templateForm.checklist = template.checklist?.length ? [...template.checklist] : ['']
  templateForm.default_reviewers = (template.default_reviewers || []).map(user => user.id)

  templateDialogVisible.value = true
  await fetchEligibleReviewers(templateForm.project)
  const eligibleIds = new Set(projectUsers.value.map(user => String(user.id)))
  templateForm.default_reviewers = templateForm.default_reviewers
    .filter(id => eligibleIds.has(String(id)))
  return true
}

const useTemplate = (template) => {
  if (!canWriteTemplate(template)) return false
  router.push({
    path: '/ai-generation/reviews/create',
    query: { template: template.id }
  })
  return true
}

const saveTemplate = async () => {
  const selectedProjectIds = templateForm.project.map(String)
  const selectedProjectsWritable = projectLoadStatus.value === 'loaded' && selectedProjectIds.length > 0 &&
    selectedProjectIds.every(id => writableProjects.value.some(project => String(project.id) === id))
  if (!templateFormRef.value || !selectedProjectsWritable || (isEdit.value && !editingTemplateCanWrite.value)) return false

  try {
    await templateFormRef.value.validate()
    saving.value = true

    const data = {
      ...templateForm,
      checklist: templateForm.checklist.filter(item => item.trim()),
      project: templateForm.project.map(Number)
    }

    if (isEdit.value) {
      await api.put(`/reviews/review-templates/${editingTemplateId.value}/`, data)
      ElMessage.success(t('reviewTemplate.updateSuccess'))
    } else {
      await api.post('/reviews/review-templates/', data)
      ElMessage.success(t('reviewTemplate.createSuccess'))
    }

    templateDialogVisible.value = false
    await fetchTemplates()
    return true

  } catch (error) {
    console.error('保存模板失败:', error)
    ElMessage.error(isEdit.value ? t('reviewTemplate.updateFailed') : t('reviewTemplate.createFailed'))
    return false
  } finally {
    saving.value = false
  }
}

const deleteTemplate = async (id) => {
  const template = templates.value.find(item => String(item.id) === String(id))
  if (!canWriteTemplate(template)) return false
  try {
    await api.delete(`/reviews/review-templates/${id}/`)
    ElMessage.success(t('reviewTemplate.deleteSuccess'))
    await fetchTemplates()
    return true
  } catch (error) {
    ElMessage.error(t('reviewTemplate.deleteFailed'))
    return false
  }
}

const resetTemplateForm = () => {
  templateForm.name = ''
  templateForm.description = ''
  templateForm.project = []
  templateForm.checklist = ['']
  templateForm.default_reviewers = []
  editingTemplateId.value = null
  editingTemplateCanWrite.value = false
}

const addChecklistItem = () => {
  templateForm.checklist.push('')
}

const removeChecklistItem = (index) => {
  if (templateForm.checklist.length > 1) {
    templateForm.checklist.splice(index, 1)
  }
}

const onProjectChange = async (projectIds) => {
  await fetchEligibleReviewers(projectIds)
  const eligibleIds = new Set(projectUsers.value.map(user => String(user.id)))
  templateForm.default_reviewers = templateForm.default_reviewers
    .filter(id => eligibleIds.has(String(id)))
}

const formatDate = (dateString) => {
  return dayjs(dateString).format('YYYY-MM-DD HH:mm')
}


onMounted(() => Promise.all([fetchTemplates(), fetchProjects()]))
</script>

<style lang="scss" scoped>
.filter-form {
  display: flex;
  flex-wrap: wrap;
  gap: 12px 0;

  :deep(.el-form-item) {
    margin-right: 16px;
    margin-bottom: 12px;
  }

  :deep(.el-select) {
    width: 240px;
  }
}

.templates-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(400px, 1fr));
  gap: 20px;
}

.template-card {
  .card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    
    .template-name {
      font-weight: 600;
      font-size: 16px;
    }
    
    .card-actions {
      display: flex;
      gap: 8px;
    }
  }
}

.template-content {
  display: flex;
  flex-direction: column;
  gap: 16px;
  
  .template-info {
    .info-item {
      display: flex;
      margin-bottom: 8px;
      
      .info-label {
        min-width: 80px;
        color: #909399;
        font-size: 14px;
      }
      
      .info-value {
        color: #303133;
        font-size: 14px;
      }
    }
  }
  
  .template-description {
    color: #606266;
    line-height: 1.6;
    font-size: 14px;
  }
  
  .template-checklist {
    .checklist-title {
      font-weight: 500;
      margin-bottom: 8px;
      color: #303133;
    }
    
    ul {
      margin: 0;
      padding-left: 20px;
      
      li {
        margin-bottom: 4px;
        color: #606266;
        font-size: 14px;
        
        &.more-items {
          color: #909399;
          font-style: italic;
        }
      }
    }
    
    .empty-checklist {
      color: #909399;
      font-size: 14px;
      font-style: italic;
    }
  }
  
  .template-reviewers {
    .reviewers-title {
      font-weight: 500;
      margin-bottom: 8px;
      color: #303133;
    }
    
    .reviewers-list {
      .reviewer-tag {
        margin-right: 8px;
        margin-bottom: 4px;
      }
      
      .empty-reviewers {
        color: #909399;
        font-size: 14px;
        font-style: italic;
      }
    }
  }
}

.empty-templates {
  grid-column: 1 / -1;
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 200px;
}

.checklist-editor {
  .checklist-item {
    display: flex;
    gap: 8px;
    margin-bottom: 8px;
    align-items: center;
  }
}
</style>
