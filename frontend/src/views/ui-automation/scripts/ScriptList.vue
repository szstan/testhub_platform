<template>
  <div class="script-list">
    <div class="page-header">
      <h1 class="page-title">{{ $t('uiAutomation.script.title') }}</h1>
      <div class="header-actions">
        <el-select v-model="selectedProject" :placeholder="$t('uiAutomation.common.selectProject')" style="width: 200px; margin-right: 15px" @change="onProjectChange">
          <el-option v-for="project in projects" :key="project.id" :label="project.name" :value="project.id" />
        </el-select>
        <el-button type="primary" @click="goToScriptEditor">
          <el-icon><Plus /></el-icon>
          {{ $t('uiAutomation.script.newScript') }}
        </el-button>
      </div>
    </div>

    <el-alert v-if="scriptLoadError" type="error" :closable="false" show-icon :title="$t('uiAutomation.script.messages.loadScriptsFailed')">
      <el-button link type="primary" @click="loadScripts">{{ $t('testcase.retry') }}</el-button>
    </el-alert>

    <el-alert
      class="script-capability"
      type="info"
      :closable="false"
      show-icon
      :title="$t('uiAutomation.script.capabilityNotice')"
    />

    <div class="main-content">
      <el-table :data="scripts" v-loading="scriptsLoading" stripe style="width: 100%">
        <el-table-column type="index" :label="$t('uiAutomation.script.index')" width="60" />
        <el-table-column :label="$t('uiAutomation.script.projectColumn')" width="150">
          <template #default="{ row }">
            {{ row.project?.name || $t('uiAutomation.script.unknownProject') }}
          </template>
        </el-table-column>
        <el-table-column prop="name" :label="$t('uiAutomation.script.nameColumn')" min-width="250" show-overflow-tooltip />
        <el-table-column :label="$t('uiAutomation.script.revision')" width="90">
          <template #default="{ row }">v{{ row.revision || 1 }}</template>
        </el-table-column>
        <el-table-column :label="$t('uiAutomation.script.languageColumn')" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.language === 'python' ? 'success' : 'primary'">
              {{ getLanguageText(row.language) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('uiAutomation.script.frameworkColumn')" width="120">
          <template #default="{ row }">
            <el-tag size="small" :type="row.framework === 'playwright' ? 'warning' : 'info'">
              {{ getFrameworkText(row.framework) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="created_at" :label="$t('uiAutomation.script.createTimeColumn')" width="180">
          <template #default="{ row }">
            {{ formatTime(row.created_at) }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('uiAutomation.script.operationColumn')" width="420" fixed="right">
          <template #default="{ row }">
            <el-button size="small" text :disabled="scriptsLoading" @click="viewScript(row)">
              <el-icon><View /></el-icon>
              {{ $t('uiAutomation.script.viewDetail') }}
            </el-button>
            <el-button size="small" text :disabled="scriptsLoading" @click="openRevisionHistory(row)">
              {{ $t('uiAutomation.script.revisionHistory') }}
            </el-button>
            <el-button size="small" text :disabled="scriptsLoading" @click="exportScript(row)">
              <el-icon><Download /></el-icon>
              {{ $t('uiAutomation.script.export') }}
            </el-button>
            <el-button size="small" text :disabled="scriptsLoading" @click="editScript(row)">
              <el-icon><Edit /></el-icon>
              {{ $t('uiAutomation.script.edit') }}
            </el-button>
            <el-button size="small" text :disabled="scriptsLoading" @click="renameScript(row)">
              <el-icon><EditPen /></el-icon>
              {{ $t('uiAutomation.script.rename') }}
            </el-button>
            <el-button size="small" text type="danger" :disabled="scriptsLoading" @click="deleteScript(row)">
              <el-icon><Delete /></el-icon>
              {{ $t('uiAutomation.script.delete') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination">
        <el-pagination
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          layout="total, sizes, prev, pager, next, jumper"
          @size-change="handleSizeChange"
          @current-change="handleCurrentChange"
        />
      </div>
    </div>

    <!-- 查看详情对话框 -->
    <el-dialog v-model="showDetailDialog" :title="$t('uiAutomation.script.scriptDetail')" width="70%">
      <div v-if="currentScript" class="script-detail">
        <el-descriptions :column="2" border>
          <el-descriptions-item :label="$t('uiAutomation.script.scriptName')" :span="2">{{ currentScript.name }}</el-descriptions-item>
          <el-descriptions-item :label="$t('uiAutomation.script.project')">{{ currentScript.project?.name || $t('uiAutomation.script.unknownProject') }}</el-descriptions-item>
          <el-descriptions-item :label="$t('uiAutomation.script.language')">{{ getLanguageText(currentScript.language) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('uiAutomation.script.framework')">{{ getFrameworkText(currentScript.framework) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('uiAutomation.script.scriptType')">{{ getScriptTypeText(currentScript.script_type) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('uiAutomation.script.createTime')" :span="2">{{ formatTime(currentScript.created_at) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('uiAutomation.script.updateTime')" :span="2">{{ formatTime(currentScript.updated_at) }}</el-descriptions-item>
        </el-descriptions>

        <div class="script-content">
          <h4>{{ $t('uiAutomation.script.scriptContent') }}</h4>
          <pre class="code-view">{{ currentScript.content || $t('uiAutomation.script.noContent') }}</pre>
        </div>
      </div>
      <template #footer>
        <el-button @click="showDetailDialog = false">{{ $t('uiAutomation.script.close') }}</el-button>
        <el-button @click="exportScript(currentScript)">
          <el-icon><Download /></el-icon>
          {{ $t('uiAutomation.script.export') }}
        </el-button>
        <el-button type="primary" @click="editScript(currentScript)">{{ $t('uiAutomation.script.editScript') }}</el-button>
      </template>
    </el-dialog>

    <!-- 脚本修订历史 -->
    <el-dialog v-model="showRevisionDialog" :title="$t('uiAutomation.script.revisionHistory')" width="820px">
      <el-alert type="info" :closable="false" show-icon :title="$t('uiAutomation.script.revisionHistoryNotice')" />
      <el-alert v-if="revisionLoadError" type="error" :closable="false" show-icon :title="$t('uiAutomation.script.messages.revisionLoadFailed')">
        <el-button link type="primary" @click="openRevisionHistory(historyScript, revisionPage)">{{ $t('testcase.retry') }}</el-button>
      </el-alert>
      <el-table :data="scriptRevisions" v-loading="revisionLoading" style="width: 100%; margin-top: 16px">
        <el-table-column :label="$t('uiAutomation.script.revision')" width="105">
          <template #default="{ row }">v{{ row.revision }}</template>
        </el-table-column>
        <el-table-column :label="$t('uiAutomation.script.revisionActionColumn')" width="110">
          <template #default="{ row }">{{ $t(`uiAutomation.script.revisionAction.${row.action}`) }}</template>
        </el-table-column>
        <el-table-column prop="changed_by_name" :label="$t('uiAutomation.script.changedBy')" width="150" />
        <el-table-column :label="$t('uiAutomation.script.changedFields')" min-width="180">
          <template #default="{ row }">{{ row.changed_fields.join(', ') }}</template>
        </el-table-column>
        <el-table-column prop="created_at" :label="$t('uiAutomation.script.updateTime')" width="180">
          <template #default="{ row }">{{ formatTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column :label="$t('uiAutomation.common.operation')" width="150" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.previous_revision" size="small" type="warning" @click="rollbackToRevision(row)">
              {{ $t('uiAutomation.script.rollbackToRevision', { revision: row.previous_revision }) }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-pagination
        v-if="revisionTotal > 100"
        :current-page="revisionPage"
        :page-size="100"
        :total="revisionTotal"
        layout="total, prev, pager, next"
        @current-change="loadRevisionPage"
      />
    </el-dialog>

    <!-- 重命名对话框 -->
    <el-dialog v-model="showRenameDialog" :title="$t('uiAutomation.script.renameScript')" width="400px">
      <el-form :model="renameForm" label-width="80px">
        <el-form-item :label="$t('uiAutomation.script.newName')">
          <el-input v-model="renameForm.newName" :placeholder="$t('uiAutomation.script.newNamePlaceholder')" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showRenameDialog = false">{{ $t('uiAutomation.common.cancel') }}</el-button>
        <el-button type="primary" @click="confirmRename">{{ $t('uiAutomation.common.confirm') }}</el-button>
      </template>
    </el-dialog>

    <!-- 编辑对话框 -->
    <el-dialog v-model="showEditDialog" :title="$t('uiAutomation.script.editScript')" width="80%" :close-on-click-modal="false">
      <div v-if="editingScript" class="script-editor">
        <div class="editor-header">
          <span class="script-name">{{ editingScript.name }}</span>
          <div class="editor-info">
            <el-tag size="small" :type="editingScript.language === 'python' ? 'success' : 'primary'">
              {{ getLanguageText(editingScript.language) }}
            </el-tag>
            <el-tag size="small" :type="editingScript.framework === 'playwright' ? 'warning' : 'info'" style="margin-left: 10px">
              {{ getFrameworkText(editingScript.framework) }}
            </el-tag>
          </div>
        </div>
        <div class="editor-container">
          <textarea
            v-model="editingScript.content"
            class="code-editor"
            :placeholder="$t('uiAutomation.script.scriptEditorPlaceholder')"
          />
        </div>
      </div>
      <template #footer>
        <el-button @click="showEditDialog = false">{{ $t('uiAutomation.common.cancel') }}</el-button>
        <el-button type="primary" @click="saveEditedScript" :loading="saving">{{ $t('uiAutomation.script.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, View, Edit, Delete, EditPen, Download } from '@element-plus/icons-vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

import {
  getUiProjects,
  getTestScripts,
  updateTestScript,
  getTestScriptRevisions,
  rollbackTestScript,
  deleteTestScript
} from '@/api/ui_automation'
import { loadUiProjectOptions } from '@/utils/ui-project-context.mjs'
import { downloadScriptFile } from '@/utils/script-download.mjs'

const router = useRouter()
const { t } = useI18n()

// 响应式数据
const projects = ref([])
const projectsLoadError = ref(false)
const selectedProject = ref('')
const scripts = ref([])
const scriptsLoading = ref(false)
const scriptLoadError = ref(false)
const currentPage = ref(1)
const pageSize = ref(20)
const total = ref(0)
let scriptsRequestId = 0
let revisionRequestId = 0
let revisionGeneration = 0
let editingProjectId = null
let renameProjectId = null

// 对话框控制
const showDetailDialog = ref(false)
const showRenameDialog = ref(false)
const showEditDialog = ref(false)
const showRevisionDialog = ref(false)

// 当前操作的脚本
const currentScript = ref(null)
const editingScript = ref(null)
const historyScript = ref(null)
const scriptRevisions = ref([])
const revisionLoading = ref(false)
const revisionLoadError = ref(false)
const revisionPage = ref(1)
const revisionTotal = ref(0)
const saving = ref(false)
const isScriptInCurrentProject = script => {
  const projectId = script?.project?.id ?? script?.project_id ?? script?.project
  return selectedProject.value !== ''
    && projectId != null
    && String(projectId) === String(selectedProject.value)
    && scripts.value.some(item => String(item.id) === String(script.id))
}
const invalidateRevisionHistory = () => {
  revisionGeneration += 1
  revisionRequestId += 1
  revisionLoading.value = false
}
const isRevisionContextCurrent = context => Boolean(
  showRevisionDialog.value
  && revisionGeneration === context.generation
  && String(selectedProject.value) === String(context.projectId)
  && String(historyScript.value?.id) === String(context.scriptId)
  && String(historyScript.value?.revision) === String(context.expectedRevision)
  && revisionPage.value === context.page
)

watch(showRevisionDialog, visible => {
  if (!visible) invalidateRevisionHistory()
}, { flush: 'sync' })

// 重命名表单
const renameForm = reactive({
  scriptId: null,
  newName: ''
})

// 加载项目列表
const loadProjects = async () => {
  try {
    projects.value = await loadUiProjectOptions(getUiProjects)
    projectsLoadError.value = false
  } catch (error) {
    projectsLoadError.value = true
    ElMessage.error(t('uiAutomation.script.messages.loadProjectsFailed'))
    console.error('获取项目列表失败:', error)
  }
}

// 加载脚本列表
const loadScripts = async () => {
  const requestId = ++scriptsRequestId
  const projectId = selectedProject.value
  const page = currentPage.value
  const size = pageSize.value
  const isCurrent = () => requestId === scriptsRequestId
    && String(selectedProject.value) === String(projectId)
    && currentPage.value === page
    && pageSize.value === size

  scripts.value = []
  if (page === 1 || !projectId) total.value = 0
  scriptLoadError.value = false
  if (!projectId) {
    scriptsLoading.value = false
    return
  }

  scriptsLoading.value = true
  try {
    const response = await getTestScripts({ project: projectId, page, page_size: size })
    if (!isCurrent()) return

    const body = response.data || {}
    const rows = Array.isArray(body.results) ? body.results : (Array.isArray(body) ? body : [])
    scripts.value = rows
    total.value = Number(body.count ?? rows.length)
  } catch (error) {
    if (!isCurrent()) return
    if (page === 1) total.value = 0
    scriptLoadError.value = true
    ElMessage.error(t('uiAutomation.script.messages.loadScriptsFailed'))
    console.error('获取脚本列表失败:', error)
  } finally {
    if (isCurrent()) scriptsLoading.value = false
  }
}

// 项目切换
const onProjectChange = async () => {
  currentPage.value = 1
  invalidateRevisionHistory()
  showRevisionDialog.value = false
  historyScript.value = null
  scriptRevisions.value = []
  currentScript.value = null
  editingScript.value = null
  showDetailDialog.value = false
  showEditDialog.value = false
  showRenameDialog.value = false
  saving.value = false
  return loadScripts()
}

// 页面大小改变
const handleSizeChange = async () => {
  currentPage.value = 1
  await loadScripts()
}

// 当前页改变
const handleCurrentChange = async () => {
  await loadScripts()
}

// 跳转到脚本编辑器
const goToScriptEditor = () => {
  router.push('/ui-automation/scripts/editor')
}

// 查看脚本详情
const viewScript = script => {
  if (!isScriptInCurrentProject(script) || scriptsLoading.value) return
  currentScript.value = { ...script }
  showDetailDialog.value = true
}

const exportScript = script => {
  if (isScriptInCurrentProject(script) && !scriptsLoading.value) downloadScriptFile(script)
}

const openRevisionHistory = async (script, page = 1) => {
  if (!isScriptInCurrentProject(script)) return
  const generation = ++revisionGeneration
  const requestId = ++revisionRequestId
  const history = { ...script, revision: script.revision || 1 }
  const context = {
    generation,
    scriptId: script.id,
    projectId: selectedProject.value,
    expectedRevision: history.revision,
    page,
  }
  historyScript.value = history
  revisionPage.value = page
  scriptRevisions.value = []
  if (page === 1) revisionTotal.value = 0
  revisionLoadError.value = false
  showRevisionDialog.value = true
  revisionLoading.value = true
  try {
    const response = await getTestScriptRevisions(script.id, { page, page_size: 100 })
    if (!isRevisionContextCurrent(context) || requestId !== revisionRequestId) return
    const body = response.data || {}
    const rows = Array.isArray(body) ? body : (Array.isArray(body.results) ? body.results : [])
    scriptRevisions.value = rows
    revisionTotal.value = Array.isArray(body) ? rows.length : Number(body.count ?? rows.length)
  } catch (error) {
    if (!isRevisionContextCurrent(context) || requestId !== revisionRequestId) return
    revisionLoadError.value = true
    ElMessage.error(t('uiAutomation.script.messages.revisionLoadFailed'))
    console.error('获取脚本修订历史失败:', error)
  } finally {
    if (isRevisionContextCurrent(context) && requestId === revisionRequestId) revisionLoading.value = false
  }
}

const loadRevisionPage = page => {
  if (historyScript.value && page !== revisionPage.value) return openRevisionHistory(historyScript.value, page)
}

const rollbackToRevision = async revision => {
  const history = historyScript.value && { ...historyScript.value }
  const context = history && {
    generation: revisionGeneration,
    scriptId: history.id,
    projectId: selectedProject.value,
    expectedRevision: history.revision,
    page: revisionPage.value,
  }
  const displayedRow = scriptRevisions.value.find(row => String(row.id) === String(revision?.id))
  if (!history || !isScriptInCurrentProject(history) || !displayedRow
    || String(displayedRow.script_id) !== String(history.id)
    || displayedRow.previous_revision !== revision.previous_revision) {
    ElMessage.error(t('uiAutomation.script.messages.revisionMismatch'))
    return
  }
  const frozenRow = { ...displayedRow }
  const targetRevision = frozenRow.previous_revision
  try {
    await ElMessageBox.confirm(
      t('uiAutomation.script.rollbackConfirm', { name: history.name, revision: targetRevision }),
      t('uiAutomation.script.revisionHistory'),
      { confirmButtonText: t('uiAutomation.common.confirm'), cancelButtonText: t('uiAutomation.common.cancel'), type: 'warning' }
    )
    const currentRow = scriptRevisions.value.find(row => String(row.id) === String(frozenRow.id))
    if (!isRevisionContextCurrent(context) || !currentRow
      || String(currentRow.script_id) !== String(history.id)
      || currentRow.previous_revision !== targetRevision) return

    const response = await rollbackTestScript(history.id, {
      history_id: frozenRow.id,
      target_revision: targetRevision,
      expected_revision: history.revision,
    })
    if (!isRevisionContextCurrent(context)) return
    const nextRevision = response.data.revision
    ElMessage.success(t('uiAutomation.script.messages.rollbackSuccess', { revision: targetRevision }))
    await loadScripts()
    if (!isRevisionContextCurrent(context)) return
    const updated = scripts.value.find(item => String(item.id) === String(history.id))
    const nextHistory = { ...history, ...(updated || {}), revision: nextRevision }
    historyScript.value = nextHistory
    await openRevisionHistory(nextHistory)
  } catch (error) {
    if (error === 'cancel' || error === 'close' || !isRevisionContextCurrent(context)) return
    if (error.response?.status === 409 || error.response?.data?.error === 'script_revision_conflict') {
      ElMessage.error(t('uiAutomation.script.messages.rollbackConflict'))
    } else {
      ElMessage.error(t('uiAutomation.script.messages.rollbackFailed'))
    }
  }
}

const editScript = script => {
  if (!isScriptInCurrentProject(script) || scriptsLoading.value) return
  editingProjectId = selectedProject.value
  editingScript.value = { ...script }
  showDetailDialog.value = false
  showEditDialog.value = true
}

// 保存编辑的脚本
const saveEditedScript = async () => {
  const script = editingScript.value && { ...editingScript.value }
  const projectId = editingProjectId
  if (!script || String(projectId) !== String(selectedProject.value)) return

  try {
    saving.value = true
    await updateTestScript(script.id, { content: script.content })
    if (String(selectedProject.value) !== String(projectId) || String(editingScript.value?.id) !== String(script.id)) return

    ElMessage.success(t('uiAutomation.script.messages.saveSuccess'))
    showEditDialog.value = false
    await loadScripts()
  } catch (error) {
    if (String(selectedProject.value) === String(projectId)) {
      ElMessage.error(t('uiAutomation.script.messages.saveFailed'))
      console.error('脚本保存失败:', error)
    }
  } finally {
    if (String(selectedProject.value) === String(projectId)) saving.value = false
  }
}

// 重命名脚本
const renameScript = script => {
  if (!isScriptInCurrentProject(script) || scriptsLoading.value) return
  renameProjectId = selectedProject.value
  renameForm.scriptId = script.id
  renameForm.newName = script.name
  showRenameDialog.value = true
}

// 确认重命名
const confirmRename = async () => {
  const scriptId = renameForm.scriptId
  const projectId = renameProjectId
  if (!renameForm.newName.trim()) {
    ElMessage.warning(t('uiAutomation.script.messages.enterNewName'))
    return
  }
  if (scriptId == null || String(projectId) !== String(selectedProject.value)) return

  try {
    await updateTestScript(scriptId, { name: renameForm.newName })
    if (String(selectedProject.value) !== String(projectId) || String(renameForm.scriptId) !== String(scriptId)) return
    ElMessage.success(t('uiAutomation.script.messages.renameSuccess'))
    showRenameDialog.value = false
    await loadScripts()
  } catch (error) {
    if (String(selectedProject.value) === String(projectId)) {
      ElMessage.error(t('uiAutomation.script.messages.renameFailed'))
      console.error('重命名失败:', error)
    }
  }
}

// 删除脚本
const deleteScript = async script => {
  if (!isScriptInCurrentProject(script) || scriptsLoading.value) return
  const frozenScript = { ...script }
  const frozenProjectId = selectedProject.value
  try {
    await ElMessageBox.confirm(
      t('uiAutomation.script.messages.deleteConfirm', { name: frozenScript.name }),
      t('uiAutomation.script.messages.confirmDelete'),
      {
        confirmButtonText: t('uiAutomation.common.confirm'),
        cancelButtonText: t('uiAutomation.common.cancel'),
        type: 'warning'
      }
    )
    if (String(selectedProject.value) !== String(frozenProjectId) || !isScriptInCurrentProject(frozenScript)) return

    await deleteTestScript(frozenScript.id)
    if (String(selectedProject.value) !== String(frozenProjectId)) return
    ElMessage.success(t('uiAutomation.script.messages.deleteSuccess'))
    await loadScripts()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close' && String(selectedProject.value) === String(frozenProjectId)) {
      ElMessage.error(t('uiAutomation.script.messages.deleteFailed'))
      console.error('删除失败:', error)
    }
  }
}

// 辅助方法
const getScriptTypeText = (type) => {
  const typeMap = {
    'CODE': t('uiAutomation.script.scriptTypes.CODE'),
    'VISUAL': t('uiAutomation.script.scriptTypes.VISUAL'),
    'KEYWORD': t('uiAutomation.script.scriptTypes.KEYWORD')
  }
  return typeMap[type] || type
}

const getLanguageText = (language) => {
  const languageMap = {
    'python': 'Python',
    'javascript': 'JavaScript'
  }
  return languageMap[language] || language || t('uiAutomation.status.unknown')
}

const getFrameworkText = (framework) => {
  const frameworkMap = {
    'playwright': 'Playwright',
    'selenium': 'Selenium'
  }
  return frameworkMap[framework] || framework || t('uiAutomation.status.unknown')
}

const formatTime = (timestamp) => {
  if (!timestamp) return ''
  return new Date(timestamp).toLocaleString()
}

// 组件挂载
onMounted(async () => {
  await loadProjects()

  if (projects.value.length > 0) {
    selectedProject.value = projects.value[0].id
    await loadScripts()
  }
})
</script>

<style scoped>
.script-list {
  height: 100vh;
  display: flex;
  flex-direction: column;
}

.page-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 20px;
  border-bottom: 1px solid #e6e6e6;
  background: white;
}

.page-title {
  margin: 0;
  font-size: 24px;
}

.header-actions {
  display: flex;
  align-items: center;
}

.main-content {
  flex: 1;
  padding: 20px;
  overflow: auto;
  background: #f5f5f5;
}

.pagination {
  margin-top: 20px;
  display: flex;
  justify-content: flex-end;
}

.script-detail {
  padding: 10px;
}

.script-content {
  margin-top: 20px;
}

.script-content h4 {
  margin: 0 0 10px 0;
  color: #333;
}

.code-view {
  background-color: #1e1e1e;
  color: #d4d4d4;
  padding: 15px;
  border-radius: 4px;
  font-family: 'Monaco', 'Menlo', 'Ubuntu Mono', monospace;
  font-size: 13px;
  line-height: 1.5;
  max-height: 400px;
  overflow: auto;
  white-space: pre-wrap;
  word-wrap: break-word;
}

.script-editor {
  display: flex;
  flex-direction: column;
  height: 600px;
}

.editor-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 15px;
  background-color: #fafafa;
  border-bottom: 1px solid #e6e6e6;
}

.script-name {
  font-weight: bold;
  font-size: 16px;
}

.editor-info {
  display: flex;
  align-items: center;
}

.editor-container {
  flex: 1;
  position: relative;
}

.code-editor {
  width: 100%;
  height: 100%;
  border: none;
  outline: none;
  resize: none;
  font-family: 'Monaco', 'Menlo', 'Ubuntu Mono', monospace;
  font-size: 14px;
  line-height: 1.5;
  padding: 15px;
  background-color: #1e1e1e;
  color: #d4d4d4;
  tab-size: 2;
}
</style>
