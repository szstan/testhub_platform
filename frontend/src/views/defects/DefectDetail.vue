<template>
  <div class="page-container">
    <div class="page-header">
      <div>
        <h1 class="page-title">{{ loaded ? defect.title : '缺陷详情' }}</h1>
        <div v-if="loaded" class="sub-title">{{ defect.code || `#${defect.id}` }}</div>
      </div>
      <div class="header-actions">
        <el-button @click="router.push('/defects/list')">
          <el-icon><Back /></el-icon>
          返回列表
        </el-button>
        <el-button v-if="loaded && canEdit" type="primary" @click="router.push(`/defects/${route.params.id}/edit`)">
          <el-icon><Edit /></el-icon>
          编辑
        </el-button>
        <el-tag v-else-if="loaded" type="info" effect="plain">{{ $t('defects.detail.readOnly') }}</el-tag>
      </div>
    </div>

    <el-skeleton v-if="loading" :rows="10" animated />
    <el-alert v-else-if="loadError" type="error" :title="loadError" :closable="false" show-icon>
      <template #default>
        <el-button size="small" @click="loadDefect">{{ $t('defects.detail.retry') }}</el-button>
      </template>
    </el-alert>
    <template v-else-if="loaded">
    <el-row :gutter="16">
      <el-col :xs="24" :lg="16">
        <el-card shadow="never" v-loading="loading">
          <template #header>
            <div class="card-header">
              <span>基本信息</span>
              <el-tag :type="getOptionType(statusOptions, defect.status)">{{ getOptionLabel(statusOptions, defect.status) }}</el-tag>
            </div>
          </template>

          <el-descriptions :column="2" border>
            <el-descriptions-item label="严重级别">
              <el-tag :type="getOptionType(severityOptions, defect.severity)">{{ getOptionLabel(severityOptions, defect.severity) }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="优先级">
              <el-tag :type="getOptionType(priorityOptions, defect.priority)">{{ getOptionLabel(priorityOptions, defect.priority) }}</el-tag>
            </el-descriptions-item>
            <el-descriptions-item label="所属项目">{{ getName(defect.project) }}</el-descriptions-item>
            <el-descriptions-item label="版本">{{ getName(defect.version) }}</el-descriptions-item>
            <el-descriptions-item label="模块">{{ defect.module || '-' }}</el-descriptions-item>
            <el-descriptions-item label="处理人">{{ getName(defect.assignee) }}</el-descriptions-item>
            <el-descriptions-item label="提交人">{{ getName(defect.reporter) }}</el-descriptions-item>
            <el-descriptions-item label="创建时间">{{ formatDate(defect.created_at) }}</el-descriptions-item>
          </el-descriptions>

          <el-divider />

          <section class="detail-section">
            <h3>缺陷描述</h3>
            <p>{{ defect.description || '-' }}</p>
          </section>
          <section class="detail-section">
            <h3>复现步骤</h3>
            <p>{{ defect.reproduce_steps || '-' }}</p>
          </section>
          <el-row :gutter="16">
            <el-col :xs="24" :md="12">
              <section class="detail-section">
                <h3>预期结果</h3>
                <p>{{ defect.expected_result || '-' }}</p>
              </section>
            </el-col>
            <el-col :xs="24" :md="12">
              <section class="detail-section">
                <h3>实际结果</h3>
                <p>{{ defect.actual_result || '-' }}</p>
              </section>
            </el-col>
          </el-row>
        </el-card>

        <el-card shadow="never" class="content-card">
          <template #header>
            <div class="card-header">
              <span>评论</span>
              <el-button v-if="canComment" type="primary" size="small" :loading="submittingComment" @click="submitComment">发表评论</el-button>
              <span v-else class="permission-note">{{ $t('defects.detail.noCommentPermission') }}</span>
            </div>
          </template>
          <el-input
            v-if="canComment"
            v-model="commentContent"
            type="textarea"
            :rows="3"
            maxlength="1000"
            show-word-limit
            placeholder="请输入评论内容"
          />
          <div v-if="comments.length" class="comment-list">
            <div v-for="comment in comments" :key="comment.id" class="comment-item">
              <div class="item-meta">
                <strong>{{ getName(comment.author) }}</strong>
                <span>{{ formatDate(comment.created_at) }}</span>
              </div>
              <p>{{ comment.content }}</p>
            </div>
          </div>
          <el-empty v-else description="暂无评论" />
        </el-card>

        <el-card shadow="never" class="content-card">
          <template #header>
            <div class="card-header">
              <span>附件</span>
              <el-upload
                v-if="canUploadAttachment"
                :show-file-list="false"
                :auto-upload="false"
                :on-change="uploadAttachment"
              >
                <el-button size="small" :loading="uploadingAttachment">
                  <el-icon><Upload /></el-icon>
                  上传附件
                </el-button>
              </el-upload>
              <span v-else class="permission-note">{{ $t('defects.detail.noAttachmentPermission') }}</span>
            </div>
          </template>
          <div v-if="attachments.length" class="attachment-list">
            <div v-for="attachment in attachments" :key="attachment.id" class="attachment-item">
              <el-link :href="attachment.file" type="primary" target="_blank">{{ attachment.name }}</el-link>
              <span>{{ getName(attachment.uploaded_by) }} · {{ formatDate(attachment.uploaded_at) }}</span>
            </div>
          </div>
          <el-empty v-else description="暂无附件" />
        </el-card>
      </el-col>

      <el-col :xs="24" :lg="8">
        <el-card shadow="never" class="side-card">
          <template #header>
            <div class="card-header">
              <span>状态操作</span>
              <el-tag :type="getOptionType(statusOptions, defect.status)">{{ getOptionLabel(statusOptions, defect.status) }}</el-tag>
            </div>
          </template>
          <p class="action-context">{{ $t('defects.detail.actorRole', { roles: actorRoleLabel }) }}</p>
          <div v-if="availableActions.length" class="action-grid">
            <el-button
              v-for="action in availableActions"
              :key="action.key"
              :type="action.type"
              @click="openAction(action.key)"
            >
              {{ action.label }}
            </el-button>
          </div>
          <el-empty v-else :description="$t('defects.detail.noStatusActions')" />
        </el-card>

        <el-card shadow="never" class="side-card">
          <template #header>流转历史</template>
          <el-timeline v-if="transitions.length">
            <el-timeline-item
              v-for="item in transitions"
              :key="item.id || item.created_at"
              :timestamp="formatDate(item.created_at)"
            >
              <div class="transition-row">
                <strong class="transition-operator">{{ getName(item.operator) }}</strong>
                <span class="transition-status">
                  <template v-if="item.from_status && item.from_status !== item.to_status">{{ getOptionLabel(statusOptions, item.from_status) }} →</template>
                  {{ getOptionLabel(statusOptions, item.to_status) }}
                </span>
                <el-tag v-if="item.target_user" size="small" type="primary" effect="plain" class="transition-target">
                  指派给 {{ getName(item.target_user) }}
                </el-tag>
              </div>
              <div v-if="item.comment" class="timeline-comment">{{ item.comment }}</div>
            </el-timeline-item>
          </el-timeline>
          <el-empty v-else description="暂无流转记录" />
        </el-card>
      </el-col>
    </el-row>
    </template>

    <el-dialog v-if="loaded" v-model="actionDialogVisible" :title="actionTitle" width="520px">
      <el-form label-width="90px">
        <el-form-item v-if="currentAction === 'assign'" label="处理人">
          <el-select
            v-model="actionForm.assignee_id"
            filterable
            remote
            clearable
            reserve-keyword
            placeholder="请选择处理人"
            class="full-width"
            :remote-method="searchAssignees"
            :loading="userOptionsLoading"
            @visible-change="handleAssigneeVisibleChange"
          >
            <el-option v-for="user in users" :key="user.id" :label="user.username || user.name" :value="user.id" />
          </el-select>
          <el-alert v-if="userOptionsError" class="directory-error" type="error" :title="userOptionsError" :closable="false" show-icon>
            <template #default>
              <el-button size="small" link @click="searchAssignees(userSearch)">重试</el-button>
            </template>
          </el-alert>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="actionForm.comment" type="textarea" :rows="4" placeholder="请输入流转备注" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="actionDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submittingAction" @click="submitAction">确认</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Back, Edit, Upload } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import api from '@/utils/api'
import * as defectApi from '@/api/defects'
import {
  addDefectComment,
  assignDefect,
  closeDefect,
  getDefect,
  rejectDefect,
  reopenDefect,
  resolveDefect,
  startProgressDefect,
  uploadDefectAttachment,
  verifyDefect
} from '@/api/defects'
import {
  getOptionLabel,
  getOptionType,
  priorityOptions,
  severityOptions,
  statusOptions
} from './options'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const loading = ref(true)
const loaded = ref(false)
const loadError = ref('')
const defect = ref({})
const transitions = ref([])
const comments = ref([])
const attachments = ref([])
const users = ref([])
const userOptionsLoading = ref(false)
const userOptionsError = ref('')
const userSearch = ref('')
const actionDialogVisible = ref(false)
const submittingAction = ref(false)
const submittingComment = ref(false)
const uploadingAttachment = ref(false)
const currentAction = ref('')
const commentContent = ref('')
const maxAttachmentSize = 10 * 1024 * 1024
const allowedAttachmentExtensions = ['.txt', '.log', '.pdf', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.doc', '.docx', '.xls', '.xlsx', '.zip']
const actionForm = reactive({
  assignee_id: '',
  comment: ''
})

const actionMap = {
  assign: { label: '指派', title: '指派缺陷', type: '', handler: assignDefect },
  start_progress: { label: '开始修复', title: '开始修复', type: 'primary', handler: startProgressDefect },
  resolve: { label: '提交修复', title: '提交修复', type: '', handler: resolveDefect },
  verify: { label: '回归通过', title: '回归通过', type: 'success', handler: verifyDefect },
  reopen: { label: '重新打开', title: '重新打开', type: 'warning', handler: reopenDefect },
  reject: { label: '驳回', title: '驳回缺陷', type: 'danger', handler: rejectDefect },
  close: { label: '关闭', title: '关闭缺陷', type: 'info', handler: closeDefect }
}

const capabilities = computed(() => defect.value.capabilities || {})
const availableActions = computed(() => {
  if (!loaded.value || !loadedScope?.()) return []
  const serverActions = capabilities.value.status_actions
  if (!Array.isArray(serverActions)) return []
  return serverActions
    .map(key => actionMap[key] ? { key, ...actionMap[key] } : null)
    .filter(Boolean)
})
const canEdit = computed(() => loaded.value && loadedScope?.() && capabilities.value.can_edit === true)
const canComment = computed(() => loaded.value && loadedScope?.() && capabilities.value.can_comment === true)
const canUploadAttachment = computed(() => loaded.value && loadedScope?.() && capabilities.value.can_upload_attachment === true)
const roleLabels = {
  owner: 'defects.roles.owner',
  admin: 'defects.roles.admin',
  developer: 'defects.roles.developer',
  tester: 'defects.roles.tester',
  viewer: 'defects.roles.viewer',
  reporter: 'defects.roles.reporter',
  assignee: 'defects.roles.assignee'
}
const actorRoleLabel = computed(() => {
  const roles = capabilities.value.actor_roles
  return Array.isArray(roles) && roles.length
    ? roles.map(role => roleLabels[role] ? t(roleLabels[role]) : role).join(', ')
    : t('defects.detail.noActorRole')
})

const actionTitle = computed(() => actionMap[currentAction.value]?.title || '状态操作')

const getName = (value) => {
  if (!value) return '-'
  if (typeof value === 'string' || typeof value === 'number') return value
  return value.name || value.username || value.title || value.id || '-'
}

const formatDate = (value) => value ? dayjs(value).format('YYYY-MM-DD HH:mm') : '-'

const assigneePageSize = 20
let disposed = false
let loadGeneration = 0
let userOptionsRequest = 0
let uploadRequest = 0
let loadedScope = null
const getAssigneeDirectory = (params) => defectApi.getDefectAssignees
  ? defectApi.getDefectAssignees(params)
  : api.get('/defects/defects/assignees/', { params })
const captureLoaded = () => loaded.value && loadedScope?.()
  ? { id: String(defect.value.id), isCurrent: loadedScope } : null

const fetchUsers = async (isCurrent, search = userSearch.value) => {
  const request = ++userOptionsRequest
  const projectId = defect.value.project?.id
  const selectedId = actionForm.assignee_id || defect.value.assignee?.id
  userOptionsLoading.value = true
  userOptionsError.value = ''
  try {
    const response = await getAssigneeDirectory({
      page: 1,
      page_size: assigneePageSize,
      search: search || undefined,
      project_id: projectId,
      selected_id: selectedId || undefined
    })
    if (request !== userOptionsRequest || !isCurrent()) return
    const data = response?.data || {}
    const selected = Object.prototype.hasOwnProperty.call(data, 'selected') ? data.selected : (
      String(defect.value.assignee?.id) === String(selectedId) ? defect.value.assignee : null
    )
    if (data.selected === null && selectedId && String(actionForm.assignee_id) === String(selectedId)) {
      actionForm.assignee_id = ''
    }
    const options = [...(selected ? [selected] : []), ...(Array.isArray(data.results) ? data.results : [])]
    users.value = [...new Map(options.filter(user => user?.id).map(user => [String(user.id), user])).values()]
  } catch (error) {
    if (request === userOptionsRequest && isCurrent()) {
      if (!users.value.length && defect.value.assignee) users.value = [defect.value.assignee]
      userOptionsError.value = '处理人选项加载失败'
      ElMessage.error(userOptionsError.value)
    }
  } finally {
    if (request === userOptionsRequest && isCurrent()) userOptionsLoading.value = false
  }
}

const searchAssignees = (search) => {
  userSearch.value = search
  if (loadedScope) return fetchUsers(loadedScope, search)
}

const handleAssigneeVisibleChange = (visible) => {
  if (visible && loadedScope) void fetchUsers(loadedScope)
}

const loadDefect = async () => {
  if (disposed) return
  const generation = ++loadGeneration
  const defectId = String(route.params.id)
  const isCurrent = () => !disposed && generation === loadGeneration && String(route.params.id) === defectId
  loadedScope = null
  loading.value = true
  loaded.value = false
  loadError.value = ''
  defect.value = {}
  transitions.value = []
  comments.value = []
  users.value = []
  userOptionsLoading.value = false
  userOptionsError.value = ''
  userSearch.value = ''
  userOptionsRequest++
  submittingAction.value = false
  submittingComment.value = false
  actionForm.assignee_id = ''
  actionForm.comment = ''
  actionDialogVisible.value = false
  try {
    const response = await getDefect(defectId)
    const data = response?.data
    if (
      !data
      || typeof data !== 'object'
      || Array.isArray(data)
      || String(data.id) !== defectId
      || !data.capabilities
      || !Array.isArray(data.capabilities.status_actions)
    ) {
      throw new Error(t('defects.detail.invalidCapabilities'))
    }
    if (!isCurrent()) return
    defect.value = data
    transitions.value = data.transitions || data.transition_records || []
    comments.value = data.comments || []
    attachments.value = data.attachments || []
    users.value = data.assignee ? [data.assignee] : []
    loadedScope = isCurrent
    loaded.value = true
    if (data.capabilities.status_actions.includes('assign')) void fetchUsers(isCurrent)
  } catch (error) {
    if (!isCurrent()) return
    const reason = error?.response?.data?.error || error?.response?.data?.detail || error?.message
    const message = t('defects.detail.loadError')
    loadError.value = reason ? `${message}: ${reason}` : message
    ElMessage.error(loadError.value)
  } finally {
    if (isCurrent()) loading.value = false
  }
}

const openAction = (action) => {
  if (!captureLoaded() || !availableActions.value.some(item => item.key === action)) return
  currentAction.value = action
  const assigneeId = defect.value.assignee?.id
  actionForm.assignee_id = users.value.some(user => String(user.id) === String(assigneeId)) ? assigneeId : ''
  actionForm.comment = ''
  actionDialogVisible.value = true
}

const submitAction = async () => {
  const scope = captureLoaded()
  if (!scope || submittingAction.value || !availableActions.value.some(item => item.key === currentAction.value)) return
  const action = actionMap[currentAction.value]
  if (!action) return
  submittingAction.value = true
  try {
    const payload = { comment: actionForm.comment }
    if (currentAction.value === 'assign') {
      if (!actionForm.assignee_id) {
        ElMessage.warning('请选择处理人')
        return
      }
      payload.assignee_id = actionForm.assignee_id
    }
    await action.handler(scope.id, payload)
    if (!scope.isCurrent()) return
    ElMessage.success('状态操作成功')
    actionDialogVisible.value = false
    await loadDefect()
  } catch (error) {
    if (scope.isCurrent()) ElMessage.error(error?.response?.data?.error || '状态操作失败')
  } finally {
    if (scope.isCurrent()) submittingAction.value = false
  }
}

const submitComment = async () => {
  const scope = captureLoaded()
  if (!scope || submittingComment.value || !canComment.value) return
  const content = commentContent.value.trim()
  if (!content) {
    ElMessage.warning('请输入评论内容')
    return
  }
  submittingComment.value = true
  try {
    await addDefectComment(scope.id, { content })
    if (!scope.isCurrent()) return
    ElMessage.success('评论已发布')
    commentContent.value = ''
    await loadDefect()
  } catch (error) {
    if (scope.isCurrent()) ElMessage.error('评论发布失败')
  } finally {
    if (scope.isCurrent()) submittingComment.value = false
  }
}

const uploadAttachment = async (uploadFile) => {
  const scope = captureLoaded()
  const request = ++uploadRequest
  if (!scope || uploadingAttachment.value || !canUploadAttachment.value || !uploadFile?.raw) return
  const fileName = uploadFile.name || uploadFile.raw.name || ''
  const ext = fileName.includes('.') ? fileName.slice(fileName.lastIndexOf('.')).toLowerCase() : ''
  if (!allowedAttachmentExtensions.includes(ext)) {
    ElMessage.warning(`仅支持 ${allowedAttachmentExtensions.join('、')} 格式的附件`)
    return
  }
  if (uploadFile.raw.size > maxAttachmentSize) {
    ElMessage.warning('附件大小不能超过 10MB')
    return
  }
  const formData = new FormData()
  formData.append('file', uploadFile.raw)
  formData.append('name', uploadFile.name)
  uploadingAttachment.value = true
  try {
    await uploadDefectAttachment(scope.id, formData)
    if (!scope.isCurrent()) return
    ElMessage.success('附件已上传')
    uploadingAttachment.value = false
    await loadDefect()
  } catch (error) {
    if (scope.isCurrent()) ElMessage.error('附件上传失败')
  } finally {
    if (request === uploadRequest) uploadingAttachment.value = false
  }
}

onBeforeUnmount(() => {
  disposed = true
  loadGeneration++
  userOptionsRequest++
  uploadRequest++
  userOptionsLoading.value = false
  loadedScope = null
  loaded.value = false
  defect.value = {}
})
watch(() => route.params.id, () => loadDefect())
onMounted(() => {
  loadDefect()
})
</script>

<style lang="scss" scoped>
.sub-title {
  margin-top: 4px;
  color: #909399;
}

.header-actions,
.card-header {
  display: flex;
  align-items: center;
  gap: 10px;
}

.card-header {
  justify-content: space-between;
}

.detail-section {
  margin-bottom: 18px;

  h3 {
    margin: 0 0 8px;
    font-size: 15px;
    color: #303133;
  }

  p {
    margin: 0;
    line-height: 1.7;
    white-space: pre-wrap;
    color: #606266;
  }
}

.side-card,
.content-card {
  margin-bottom: 16px;
}

.action-context,
.permission-note {
  margin: 0 0 10px;
  color: #909399;
  font-size: 12px;
}

.action-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;

  .el-button {
    margin-left: 0;
  }
}

.timeline-comment {
  margin-top: 4px;
  color: #909399;
  font-size: 12px;
}

.transition-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.transition-operator {
  color: #303133;
}

.transition-status {
  color: #606266;
}

.comment-list,
.attachment-list {
  margin-top: 16px;
}

.comment-item,
.attachment-item {
  padding: 12px 0;
  border-bottom: 1px solid #ebeef5;

  &:last-child {
    border-bottom: 0;
    padding-bottom: 0;
  }
}

.item-meta,
.attachment-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  color: #909399;
  font-size: 12px;
}

.comment-item p {
  margin: 8px 0 0;
  color: #303133;
  line-height: 1.7;
  white-space: pre-wrap;
}

.full-width {
  width: 100%;
}
</style>
