<template>
  <div class="page-container">
    <div class="page-header">
      <h1 class="page-title">{{ $t('reviewList.title') }}</h1>
      <div>
        <el-button type="primary" @click="createReview" :disabled="projectLoadStatus !== 'loaded' || writableProjects.length === 0">
          <el-icon><Plus /></el-icon>
          {{ $t('reviewList.createReview') }}
        </el-button>
      </div>
    </div>

    <el-alert
      v-if="projectLoadStatus === 'loaded' && writableProjects.length === 0"
      class="readonly-notice"
      type="info"
      :closable="false"
      :title="$t('reviewList.readOnlyNoWritableProjects')"
    />

    <div class="filter-bar">
      <el-form :inline="true" :model="filters" class="filter-form">
        <el-form-item :label="$t('reviewList.project')">
          <el-select v-model="filters.project" :placeholder="$t('reviewList.selectProject')" clearable @change="onProjectFilterChange">
            <el-option
              v-for="project in projects"
              :key="project.id"
              :label="project.name"
              :value="project.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('reviewList.status')">
          <el-select v-model="filters.status" :placeholder="$t('reviewList.selectStatus')" clearable @change="applyFilters">
            <el-option :label="$t('reviewList.statusPending')" value="pending" />
            <el-option :label="$t('reviewList.statusInProgress')" value="in_progress" />
            <el-option :label="$t('reviewList.statusApproved')" value="approved" />
            <el-option :label="$t('reviewList.statusRejected')" value="rejected" />
            <el-option :label="$t('reviewList.statusCancelled')" value="cancelled" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('reviewList.reviewer')">
          <el-select v-model="filters.reviewer" :placeholder="$t('reviewList.selectReviewer')" clearable @change="applyFilters">
            <el-option
              v-for="user in users"
              :key="user.id"
              :label="user.username"
              :value="user.id"
            />
          </el-select>
        </el-form-item>
      </el-form>
    </div>

    <div class="table-container">
      <el-table :data="reviews" v-loading="loading" stripe>
        <el-table-column prop="title" :label="$t('reviewList.reviewTitle')" min-width="200" show-overflow-tooltip />
        <el-table-column :label="$t('reviewList.reviewProject')" width="200">
          <template #default="{ row }">
            <span v-if="row.projects && row.projects.length > 0">
              {{ row.projects.map(p => p.name).join(', ') }}
            </span>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('reviewList.reviewStatus')" width="120">
          <template #default="{ row }">
            <el-tag :type="getStatusType(row.status)">{{ getStatusText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('reviewList.priority')" width="100">
          <template #default="{ row }">
            <el-tag :class="`priority-tag ${row.priority}`">{{ getPriorityText(row.priority) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="creator.username" :label="$t('reviewList.creator')" width="120" />
        <el-table-column :label="$t('reviewList.testcaseCount')" width="100">
          <template #default="{ row }">
            {{ row.testcases?.length || 0 }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('reviewList.progress')" width="120">
          <template #default="{ row }">
            <el-progress
              :percentage="getReviewProgress(row)"
              :color="getProgressColor(row)"
              :stroke-width="6"
            />
          </template>
        </el-table-column>
        <el-table-column prop="deadline" :label="$t('reviewList.deadline')" width="160">
          <template #default="{ row }">
            {{ row.deadline ? formatDate(row.deadline) : $t('reviewList.noDeadline') }}
          </template>
        </el-table-column>
        <el-table-column prop="created_at" :label="$t('reviewList.createdAt')" width="160">
          <template #default="{ row }">
            {{ formatDate(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('reviewList.actions')" width="200" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="viewReview(row.id)">{{ $t('reviewList.detail') }}</el-button>
            <el-tag v-if="!canWriteReview(row)" size="small" type="info">{{ $t('reviewList.readOnly') }}</el-tag>
            <el-button v-if="canReview(row)" link type="success" @click="submitReview(row)">{{ $t('reviewList.review') }}</el-button>
            <el-button v-if="canEdit(row)" link type="warning" @click="editReview(row.id)">{{ $t('reviewList.edit') }}</el-button>
            <el-popconfirm
              v-if="canDelete(row)"
              :title="$t('reviewList.deleteConfirm')"
              @confirm="deleteReview(row.id)"
            >
              <template #reference>
                <el-button link type="danger">{{ $t('reviewList.delete') }}</el-button>
              </template>
            </el-popconfirm>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination-container">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.size"
          :total="pagination.total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          @size-change="onPageSizeChange"
          @current-change="fetchReviews"
        />
      </div>
    </div>

    <!-- 评审对话框 -->
    <el-dialog v-model="reviewDialogVisible" :title="$t('reviewList.submitReview')" width="600px">
      <el-form :model="reviewForm" label-width="80px">
        <el-form-item :label="$t('reviewList.reviewResult')" required>
          <el-radio-group v-model="reviewForm.status">
            <el-radio-button label="approved">{{ $t('reviewList.approved') }}</el-radio-button>
            <el-radio-button label="rejected">{{ $t('reviewList.rejected') }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="$t('reviewList.reviewComment')">
          <el-input
            v-model="reviewForm.comment"
            type="textarea"
            :rows="4"
            :placeholder="$t('reviewList.reviewCommentPlaceholder')"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="reviewDialogVisible = false">{{ $t('reviewList.cancel') }}</el-button>
        <el-button type="primary" @click="confirmSubmitReview">{{ $t('reviewList.submit') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import api from '@/utils/api'
import dayjs from 'dayjs'
import { useUserStore } from '@/stores/user'

const router = useRouter()
const userStore = useUserStore()
const { t } = useI18n()

const reviews = ref([])
const projects = ref([])
const writableProjects = computed(() => projects.value.filter(project => project.can_write === true))
const projectLoadStatus = ref('loading')
const users = ref([])
const loading = ref(false)
const reviewDialogVisible = ref(false)
const currentReview = ref(null)
let reviewerRequestId = 0

const filters = reactive({
  project: '',
  status: '',
  reviewer: ''
})

const pagination = reactive({
  page: 1,
  size: 20,
  total: 0
})

const reviewForm = reactive({
  status: 'approved',
  comment: ''
})

const fetchReviews = async () => {
  loading.value = true
  try {
    const params = {
      page: pagination.page,
      page_size: pagination.size,
      ...filters
    }
    Object.keys(params).forEach(key => params[key] === '' && delete params[key])

    const response = await api.get('/reviews/reviews/', { params })
    reviews.value = response.data.results || []
    pagination.total = response.data.count || 0
  } catch (error) {
    ElMessage.error(t('reviewList.fetchListFailed'))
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
    console.error('获取项目列表失败:', error)
  }
}

const fetchEligibleReviewers = async (projectId = filters.project) => {
  const requestId = ++reviewerRequestId
  if (!projectId) users.value = []
  try {
    const params = projectId ? { projects: String(projectId) } : {}
    const response = await api.get('/reviews/reviews/eligible-reviewers/', { params })
    if (requestId !== reviewerRequestId) return false
    users.value = Array.isArray(response.data) ? response.data : response.data?.results || []
    return true
  } catch (error) {
    if (requestId === reviewerRequestId) {
      console.error('Fetch eligible reviewers failed:', error)
      users.value = []
    }
    return false
  }
}

const applyFilters = () => {
  pagination.page = 1
  return fetchReviews()
}

const onProjectFilterChange = async () => {
  pagination.page = 1
  await fetchEligibleReviewers(filters.project)
  if (filters.reviewer && !users.value.some(user => String(user.id) === String(filters.reviewer))) {
    filters.reviewer = ''
  }
  await fetchReviews()
}

const onPageSizeChange = () => {
  pagination.page = 1
  return fetchReviews()
}

const createReview = () => {
  if (projectLoadStatus.value !== 'loaded' || writableProjects.value.length === 0) return false
  router.push('/ai-generation/reviews/create')
  return true
}

const viewReview = (id) => {
  router.push(`/ai-generation/reviews/${id}`)
}

const editReview = (id) => {
  const review = reviews.value.find(item => String(item.id) === String(id))
  if (!canEdit(review)) return false
  router.push(`/ai-generation/reviews/${id}/edit`)
  return true
}

const submitReview = (review) => {
  if (!canReview(review)) return
  currentReview.value = review
  reviewForm.status = 'approved'
  reviewForm.comment = ''
  reviewDialogVisible.value = true
}

const confirmSubmitReview = async () => {
  if (!currentReview.value || !canReview(currentReview.value)) return
  try {
    await api.post(`/reviews/reviews/${currentReview.value.id}/submit_review/`, reviewForm)
    ElMessage.success(t('reviewList.submitSuccess'))
    reviewDialogVisible.value = false
    pagination.page = 1
    await fetchReviews()
  } catch (error) {
    ElMessage.error(t('reviewList.submitFailed'))
  }
}

const deleteReview = async (id) => {
  const review = reviews.value.find(item => String(item.id) === String(id))
  if (!canDelete(review)) return false
  try {
    await api.delete(`/reviews/reviews/${id}/`)
    ElMessage.success(t('reviewList.deleteSuccess'))
    pagination.total = Math.max(0, pagination.total - 1)
    pagination.page = Math.min(pagination.page, Math.max(1, Math.ceil(pagination.total / pagination.size)))
    await fetchReviews()
    return true
  } catch (error) {
    ElMessage.error(t('reviewList.deleteFailed'))
    return false
  }
}

const getStatusType = (status) => {
  const typeMap = {
    pending: 'warning',
    in_progress: 'primary',
    approved: 'success',
    rejected: 'danger',
    cancelled: 'info'
  }
  return typeMap[status] || 'info'
}

const getStatusText = (status) => {
  const textMap = {
    pending: t('reviewList.statusPending'),
    in_progress: t('reviewList.statusInProgress'),
    approved: t('reviewList.statusApproved'),
    rejected: t('reviewList.statusRejected'),
    cancelled: t('reviewList.statusCancelled')
  }
  return textMap[status] || status
}

const getPriorityText = (priority) => {
  const textMap = {
    low: t('reviewList.priorityLow'),
    medium: t('reviewList.priorityMedium'),
    high: t('reviewList.priorityHigh'),
    urgent: t('reviewList.priorityCritical')
  }
  return textMap[priority] || priority
}

const getReviewProgress = (review) => {
  const assignments = review.assignments || []
  if (assignments.length === 0) return 0
  
  const completedCount = assignments.filter(a => a.status !== 'pending').length
  return Math.round((completedCount / assignments.length) * 100)
}

const getProgressColor = (review) => {
  const progress = getReviewProgress(review)
  if (progress === 100) return '#67c23a'
  if (progress >= 50) return '#e6a23c'
  return '#f56c6c'
}

const canWriteReview = (review) => {
  return Array.isArray(review?.projects) && review.projects.length > 0 &&
    review.projects.every(project => project.can_write === true)
}

const canReview = (review) => {
  return canWriteReview(review) && review.assignments?.some(a =>
    a.reviewer.id === userStore.user?.id && a.status === 'pending'
  )
}

const canEdit = (review) => {
  return canWriteReview(review) && review.creator?.id === userStore.user?.id && ['pending', 'in_progress'].includes(review.status)
}

const canDelete = (review) => {
  return canWriteReview(review) && review.creator?.id === userStore.user?.id && review.status === 'pending'
}

const formatDate = (dateString) => {
  return dayjs(dateString).format('YYYY-MM-DD HH:mm')
}

onMounted(() => Promise.all([fetchReviews(), fetchProjects(), fetchEligibleReviewers()]))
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

.priority-tag {
  &.low { color: #67c23a; }
  &.medium { color: #e6a23c; }
  &.high { color: #f56c6c; }
  &.urgent { color: #f56c6c; font-weight: bold; }
}
</style>
