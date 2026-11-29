<template>
  <div class="page-container">
    <div class="page-header">
      <h1 class="page-title">{{ $t('project.projectDetail') }}</h1>
      <el-button type="primary" @click="$router.back()"><el-icon><ArrowLeft /></el-icon>{{ $t('common.back') }}</el-button>
    </div>
    <el-alert v-if="loadError" :title="loadError" type="error" :closable="false" show-icon>
      <el-button @click="fetchProject">{{ $t('project.retry') }}</el-button>
    </el-alert>
    <div v-loading="loading" class="card-container">
      <el-tabs v-model="activeTab">
        <el-tab-pane :label="$t('project.projectInfo')" name="info">
          <el-descriptions v-if="project" :column="2" border>
            <el-descriptions-item :label="$t('project.projectName')">{{ project.name }}</el-descriptions-item>
            <el-descriptions-item :label="$t('project.status')"><el-tag :type="getStatusType(project.status)">{{ getStatusText(project.status) }}</el-tag></el-descriptions-item>
            <el-descriptions-item :label="$t('project.owner')">{{ project.owner?.username }}</el-descriptions-item>
            <el-descriptions-item :label="$t('project.createdAt')">{{ formatDate(project.created_at) }}</el-descriptions-item>
            <el-descriptions-item :label="$t('project.projectDescription')" :span="2">{{ project.description || $t('project.noDescription') }}</el-descriptions-item>
          </el-descriptions>
        </el-tab-pane>
        <el-tab-pane :label="$t('project.projectMembers')" name="members">
          <div class="members-section">
            <el-button v-if="canManage" type="primary" @click="openMemberDialog">{{ $t('project.addMember') }}</el-button>
            <el-table :data="project?.members || []" style="width: 100%; margin-top: 20px;">
              <el-table-column prop="user.username" :label="$t('project.username')" />
              <el-table-column prop="user.email" :label="$t('project.email')" />
              <el-table-column :label="$t('project.role')"><template #default="{ row }">{{ roleLabel(row.role) }}</template></el-table-column>
              <el-table-column :label="$t('project.joinedAt')"><template #default="{ row }">{{ formatDate(row.joined_at) }}</template></el-table-column>
              <el-table-column v-if="canManage" :label="$t('project.actions')" width="110">
                <template #default="{ row }"><el-button size="small" type="danger" :loading="removingMember === row.id" :disabled="Boolean(removingMember)" @click="removeMember(row)">{{ $t('common.delete') }}</el-button></template>
              </el-table-column>
            </el-table>
          </div>
        </el-tab-pane>
        <el-tab-pane :label="$t('project.environments')" name="environments">
          <div class="environments-section">
            <el-button v-if="canWrite" type="primary" @click="openEnvironmentDialog">{{ $t('project.addEnvironment') }}</el-button>
            <el-table :data="project?.environments || []" style="width: 100%; margin-top: 20px;">
              <el-table-column prop="name" :label="$t('project.environmentName')" />
              <el-table-column prop="base_url" :label="$t('project.baseUrl')" />
              <el-table-column prop="description" :label="$t('project.description')" />
              <el-table-column :label="$t('project.defaultEnvironment')"><template #default="{ row }"><el-tag v-if="row.is_default" type="success">{{ $t('project.yes') }}</el-tag><span v-else>{{ $t('project.no') }}</span></template></el-table-column>
            </el-table>
          </div>
        </el-tab-pane>
      </el-tabs>
    </div>
    <el-dialog v-model="showAddMemberDialog" :title="$t('project.addMember')" :close-on-click-modal="false" :before-close="closeMemberDialog" width="480px">
      <el-form ref="memberFormRef" :model="memberForm" :rules="memberRules" :disabled="savingMember" label-width="100px" @submit.prevent="submitMember">
        <el-form-item :label="$t('project.username')" prop="username"><el-input v-model="memberForm.username" maxlength="150" :placeholder="$t('project.memberUsernamePlaceholder')" /></el-form-item>
        <el-form-item :label="$t('project.role')" prop="role"><el-select v-model="memberForm.role"><el-option v-for="role in memberRoles" :key="role" :value="role" :label="roleLabel(role)" /></el-select></el-form-item>
      </el-form>
      <template #footer><el-button :disabled="savingMember" @click="showAddMemberDialog = false">{{ $t('common.cancel') }}</el-button><el-button type="primary" :loading="savingMember" @click="submitMember">{{ $t('common.save') }}</el-button></template>
    </el-dialog>
    <el-dialog v-model="showAddEnvDialog" :title="$t('project.addEnvironment')" :close-on-click-modal="false" :before-close="closeEnvironmentDialog" width="560px">
      <el-form ref="environmentFormRef" :model="environmentForm" :rules="environmentRules" :disabled="savingEnvironment" label-width="100px" @submit.prevent="submitEnvironment">
        <el-form-item :label="$t('project.environmentName')" prop="name"><el-input v-model="environmentForm.name" maxlength="100" /></el-form-item>
        <el-form-item :label="$t('project.baseUrl')" prop="base_url"><el-input v-model="environmentForm.base_url" maxlength="200" placeholder="https://example.com" /></el-form-item>
        <el-form-item :label="$t('project.description')"><el-input v-model="environmentForm.description" type="textarea" :rows="3" /></el-form-item>
        <el-form-item :label="$t('project.defaultEnvironment')"><el-switch v-model="environmentForm.is_default" /></el-form-item>
      </el-form>
      <template #footer><el-button :disabled="savingEnvironment" @click="showAddEnvDialog = false">{{ $t('common.cancel') }}</el-button><el-button type="primary" :loading="savingEnvironment" @click="submitEnvironment">{{ $t('common.save') }}</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowLeft } from '@element-plus/icons-vue'
import { useUserStore } from '@/stores/user'
import api from '@/utils/api'
import dayjs from 'dayjs'

const route = useRoute()
const userStore = useUserStore()
const { t } = useI18n()
const project = ref(null)
const loading = ref(false)
const loadError = ref('')
const activeTab = ref('info')
const showAddMemberDialog = ref(false)
const showAddEnvDialog = ref(false)
const savingMember = ref(false)
const savingEnvironment = ref(false)
const removingMember = ref(null)
const memberFormRef = ref(null)
const environmentFormRef = ref(null)
const memberForm = reactive({ username: '', role: 'tester' })
const environmentForm = reactive({ name: '', base_url: '', description: '', is_default: false })
const memberRoles = ['admin', 'developer', 'tester', 'viewer']
const scopeKey = () => `${route.params.id}:${userStore.user?.id ?? ''}:${userStore.getSessionGeneration?.() ?? ''}`
const canManage = computed(() => Boolean(project.value && (project.value.can_manage ?? (userStore.isAdmin || project.value.owner?.id === userStore.user?.id))))
const canWrite = computed(() => Boolean(project.value && (project.value.can_write ?? (canManage.value || project.value.members?.some(row => row.user?.id === userStore.user?.id && ['owner', 'admin', 'developer', 'tester'].includes(row.role))))))
const memberRules = { username: [{ required: true, whitespace: true, message: t('project.memberUsernameRequired'), trigger: 'blur' }], role: [{ required: true, message: t('project.memberRoleRequired'), trigger: 'change' }] }
const environmentRules = {
  name: [{ required: true, whitespace: true, message: t('project.environmentNameRequired'), trigger: 'blur' }],
  base_url: [{ required: true, message: t('project.environmentUrlRequired'), trigger: 'blur' }, { type: 'url', message: t('project.environmentUrlInvalid'), trigger: 'blur' }]
}
let projectRequest = 0

function errorText(error, fallback) {
  const data = error.response?.data
  return data && typeof data === 'object' ? Object.values(data).flat().find(value => typeof value === 'string') || t(fallback) : t(fallback)
}
async function fetchProject() {
  const request = ++projectRequest
  const scope = scopeKey()
  loading.value = true
  loadError.value = ''
  try {
    const response = await api.get(`/projects/${route.params.id}/`)
    if (request !== projectRequest || scope !== scopeKey()) return false
    project.value = response.data
    return true
  } catch (error) {
    if (request === projectRequest && scope === scopeKey()) loadError.value = errorText(error, 'project.fetchDetailFailed')
    return false
  } finally { if (request === projectRequest) loading.value = false }
}
watch(scopeKey, () => {
  project.value = null
  showAddMemberDialog.value = false
  showAddEnvDialog.value = false
  void fetchProject()
}, { immediate: true })

function openMemberDialog() {
  if (!canManage.value || savingMember.value) return false
  Object.assign(memberForm, { username: '', role: 'tester' })
  memberFormRef.value?.clearValidate()
  showAddMemberDialog.value = true
  return true
}
function closeMemberDialog(done) { if (!savingMember.value) done() }
async function submitMember() {
  if (!canManage.value || savingMember.value || !memberFormRef.value) return false
  const scope = scopeKey()
  const projectId = route.params.id
  savingMember.value = true
  try { await memberFormRef.value.validate() } catch { savingMember.value = false; return false }
  if (scope !== scopeKey() || !canManage.value) { savingMember.value = false; return false }
  const payload = { username: memberForm.username.trim(), role: memberForm.role }
  try {
    const response = await api.post(`/projects/${projectId}/members/add/`, payload)
    if (scope !== scopeKey()) return false
    project.value.members = [...(project.value.members || []), response.data]
    showAddMemberDialog.value = false
    ElMessage.success(t('project.memberAddSuccess'))
    return true
  } catch (error) {
    if (scope === scopeKey()) ElMessage.error(errorText(error, 'project.memberAddFailed'))
    return false
  } finally { savingMember.value = false }
}
function openEnvironmentDialog() {
  if (!canWrite.value || savingEnvironment.value) return false
  Object.assign(environmentForm, { name: '', base_url: '', description: '', is_default: false })
  environmentFormRef.value?.clearValidate()
  showAddEnvDialog.value = true
  return true
}
function closeEnvironmentDialog(done) { if (!savingEnvironment.value) done() }
async function submitEnvironment() {
  if (!canWrite.value || savingEnvironment.value || !environmentFormRef.value) return false
  const scope = scopeKey()
  const projectId = route.params.id
  savingEnvironment.value = true
  try { await environmentFormRef.value.validate() } catch { savingEnvironment.value = false; return false }
  if (scope !== scopeKey() || !canWrite.value) { savingEnvironment.value = false; return false }
  const payload = { ...environmentForm, name: environmentForm.name.trim(), base_url: environmentForm.base_url.trim() }
  try {
    const response = await api.post(`/projects/${projectId}/environments/`, payload)
    if (scope !== scopeKey()) return false
    const environments = (project.value.environments || []).map(row => payload.is_default ? { ...row, is_default: false } : row)
    project.value.environments = [...environments, response.data]
    showAddEnvDialog.value = false
    ElMessage.success(t('project.environmentAddSuccess'))
    return true
  } catch (error) {
    if (scope === scopeKey()) ElMessage.error(errorText(error, 'project.environmentAddFailed'))
    return false
  } finally { savingEnvironment.value = false }
}
async function removeMember(member) {
  if (!canManage.value || removingMember.value) return false
  const scope = scopeKey()
  const projectId = route.params.id
  try { await ElMessageBox.confirm(t('project.memberDeleteConfirm'), t('common.warning')) } catch { return false }
  if (scope !== scopeKey() || !canManage.value) return false
  removingMember.value = member.id
  try {
    await api.delete(`/projects/${projectId}/members/${member.id}/`)
    if (scope !== scopeKey()) return false
    project.value.members = project.value.members.filter(row => row.id !== member.id)
    ElMessage.success(t('project.memberDeleteSuccess'))
    return true
  } catch (error) {
    if (scope === scopeKey()) ElMessage.error(errorText(error, 'project.memberDeleteFailed'))
    return false
  } finally { removingMember.value = null }
}
const roleLabel = role => memberRoles.includes(role) || role === 'owner' ? t(`project.roles.${role}`) : role
const getStatusType = status => ({ active: 'success', paused: 'warning', completed: 'info', archived: 'info' })[status] || 'info'
const getStatusText = status => ['active', 'paused', 'completed', 'archived'].includes(status) ? t(`project.${status}`) : status
const formatDate = value => value ? dayjs(value).format('YYYY-MM-DD HH:mm') : '—'
</script>

<style lang="scss" scoped>
.members-section, .environments-section { padding: 20px 0; }
</style>
