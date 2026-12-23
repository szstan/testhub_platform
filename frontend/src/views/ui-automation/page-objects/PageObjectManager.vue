<template>
  <div class="page-object-manager">
    <div class="page-header">
      <h1 class="page-title">{{ $t('uiAutomation.pageObject.title') }}</h1>
      <div class="header-actions">
        <el-select v-model="projectId" :placeholder="$t('uiAutomation.common.selectProject')" style="width: 200px; margin-right: 15px" @change="onProjectChange">
          <el-option v-for="project in projects" :key="project.id" :label="project.name" :value="project.id" />
        </el-select>
        <el-button type="primary" @click="showCreateDialog = true">
          <el-icon><Plus /></el-icon>
          {{ $t('uiAutomation.pageObject.newPageObject') }}
        </el-button>
      </div>
    </div>

    <el-alert v-if="projectsLoadError" type="error" :closable="false" show-icon :title="$t('uiAutomation.pageObject.messages.loadProjectsFailed')">
      <el-button link type="primary" @click="loadProjects">{{ $t('testcase.retry') }}</el-button>
    </el-alert>
    <el-alert v-if="pageObjectsLoadError" type="error" :closable="false" show-icon :title="$t('uiAutomation.pageObject.messages.loadPageObjectsFailed')">
      <el-button link type="primary" @click="loadPageObjects">{{ $t('testcase.retry') }}</el-button>
    </el-alert>
    <el-alert type="info" :closable="false" show-icon :title="$t('uiAutomation.pageObject.publicComponentNotice')" />

    <div class="main-content">
      <!-- 页面对象列表 -->
      <div class="left-panel">
        <div class="panel-header">
          <h3>{{ $t('uiAutomation.pageObject.pageObjectList') }}</h3>
          <el-input
            v-model="searchText"
            :placeholder="$t('uiAutomation.pageObject.searchPlaceholder')"
            clearable
            size="small"
            style="width: 200px"
          >
            <template #prefix>
              <el-icon><Search /></el-icon>
            </template>
          </el-input>
        </div>

        <div class="page-object-list" v-loading="pageObjectsLoading">
          <div
            v-for="pageObject in filteredPageObjects"
            :key="pageObject.id"
            class="page-object-item"
            :class="{ active: selectedPageObject?.id === pageObject.id }"
            @click="selectPageObject(pageObject)"
          >
            <div class="item-header">
              <h4>{{ pageObject.name }}</h4>
              <div class="item-actions">
                <el-button size="small" text @click.stop="editPageObject(pageObject)">
                  <el-icon><Edit /></el-icon>
                </el-button>
                <el-button size="small" text type="danger" @click.stop="deletePageObject(pageObject.id)">
                  <el-icon><Delete /></el-icon>
                </el-button>
              </div>
            </div>
            <div class="item-meta">
              <span class="class-name">{{ pageObject.class_name }}</span>
              <el-tag size="small" type="info">{{ pageObject.elements_count || 0 }} {{ $t('uiAutomation.pageObject.elementsCount') }}</el-tag>
            </div>
            <div class="item-description" v-if="pageObject.description">
              {{ pageObject.description }}
            </div>
          </div>
        </div>
      </div>

      <!-- 页面对象详情和设计器 -->
      <div class="right-panel">
        <div v-if="selectedPageObject" class="page-object-detail">
          <div class="detail-header">
            <h3>{{ selectedPageObject.name }}</h3>
            <div class="header-actions">
              <el-button size="small" @click="showAddElementDialog = true" :disabled="availableElementsLoading || availableElementsLoadError || pageObjectElementsLoading">
                <el-icon><Plus /></el-icon>
                {{ $t('uiAutomation.pageObject.addElement') }}
              </el-button>
              <el-button size="small" type="success" @click="generateCode">
                <el-icon><Document /></el-icon>
                {{ $t('uiAutomation.pageObject.generateCode') }}
              </el-button>
            </div>
          </div>

          <el-tabs v-model="activeTab" type="border-card">
            <!-- 元素设计 -->
            <el-tab-pane :label="$t('uiAutomation.pageObject.elementsDesign')" name="design">
              <div class="design-area">
                <div class="element-library">
                  <h4>{{ $t('uiAutomation.pageObject.availableElements') }}</h4>
                  <el-input
                    v-model="elementFilter"
                    :placeholder="$t('uiAutomation.pageObject.searchElements')"
                    clearable
                    size="small"
                    style="margin-bottom: 10px"
                  >
                    <template #prefix>
                      <el-icon><Search /></el-icon>
                    </template>
                  </el-input>

        <div class="element-list" v-loading="availableElementsLoading">
                    <el-alert v-if="availableElementsLoadError" type="error" :closable="false" show-icon :title="$t('uiAutomation.pageObject.messages.loadAvailableElementsFailed')">
                      <el-button link type="primary" @click="loadAvailableElements">{{ $t('testcase.retry') }}</el-button>
                    </el-alert>
                    <div
                      v-for="element in filteredElements"
                      :key="element.id"
                      class="element-item"
                      draggable
                      @dragstart="handleDragStart($event, element)"
                    >
                      <el-icon class="element-icon">
                        <component :is="getElementIcon(element.element_type)" />
                      </el-icon>
                      <span class="element-name">{{ element.name }}</span>
                      <el-tag size="small" :type="getElementTypeTag(element.element_type)">
                        {{ getElementTypeText(element.element_type) }}
                      </el-tag>
                    </div>
                  </div>
                </div>

                <div class="design-canvas">
                  <h4>{{ $t('uiAutomation.pageObject.pageObjectElements') }}</h4>
                  <div class="canvas-drop-zone" v-loading="pageObjectElementsLoading" @drop="handleDrop" @dragover.prevent @dragenter.prevent>
                    <el-alert v-if="pageObjectElementsError" type="error" :closable="false" show-icon :title="$t('uiAutomation.pageObject.messages.loadPageObjectElementsFailed')">
                      <el-button link type="primary" @click="selectedPageObject && selectPageObject(selectedPageObject)">{{ $t('testcase.retry') }}</el-button>
                    </el-alert>
                    <div v-if="pageObjectElements.length === 0" class="empty-canvas">
                      <el-empty :description="$t('uiAutomation.pageObject.dragElementHint')" />
                    </div>
                    <div v-else class="element-canvas">
                      <div
                        v-for="(poElement, index) in pageObjectElements"
                        :key="poElement.id"
                        class="canvas-element"
                        @click="selectCanvasElement(poElement)"
                      >
                        <div class="element-header">
                          <el-icon>
                            <component :is="getElementIcon(poElement.element.element_type)" />
                          </el-icon>
                          <span class="method-name">{{ poElement.method_name }}</span>
                          <div class="element-actions">
                            <el-button size="small" text @click="editCanvasElement(poElement)">
                              <el-icon><Edit /></el-icon>
                            </el-button>
                            <el-button size="small" text type="danger" @click="removeCanvasElement(poElement.id)">
                              <el-icon><Delete /></el-icon>
                            </el-button>
                          </div>
                        </div>
                        <div class="element-meta">
                          <span class="element-name">{{ poElement.element.name }}</span>
                          <el-tag size="small" :type="poElement.is_property ? 'success' : 'primary'">
                            {{ poElement.is_property ? $t('uiAutomation.pageObject.property') : $t('uiAutomation.pageObject.method') }}
                          </el-tag>
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>
            </el-tab-pane>

            <!-- 代码预览 -->
            <el-tab-pane :label="$t('uiAutomation.pageObject.codePreview')" name="code">
              <div class="code-preview">
                <div class="code-controls">
                  <el-select v-model="codeLanguage" size="small" style="width: 120px">
                    <el-option label="JavaScript" value="javascript" />
                    <el-option label="Python" value="python" />
                  </el-select>
                  <el-button size="small" type="primary" @click="generateCode" :disabled="pageObjectElementsLoading">
                    {{ $t('uiAutomation.pageObject.refreshCode') }}
                  </el-button>
                  <el-button size="small" @click="copyCode">
                    {{ $t('uiAutomation.pageObject.copyCode') }}
                  </el-button>
                </div>
                <div class="code-display">
                  <el-input
                    v-model="generatedCode"
                    type="textarea"
                    :rows="20"
                    readonly
                    class="code-textarea"
                  />
                </div>
              </div>
            </el-tab-pane>

            <!-- 属性配置 -->
            <el-tab-pane :label="$t('uiAutomation.pageObject.propertiesConfig')" name="properties">
              <div class="properties-panel" v-if="selectedCanvasElement">
                <h4>{{ $t('uiAutomation.pageObject.elementPropertiesConfig') }}</h4>
                <el-form :model="selectedCanvasElement" label-width="100px">
                  <el-form-item :label="$t('uiAutomation.pageObject.methodName')">
                    <el-input v-model="selectedCanvasElement.method_name" @change="updateCanvasElement" />
                  </el-form-item>
                  <el-form-item :label="$t('uiAutomation.pageObject.type')">
                    <el-radio-group v-model="selectedCanvasElement.is_property" @change="updateCanvasElement">
                      <el-radio :label="true">{{ $t('uiAutomation.pageObject.property') }}</el-radio>
                      <el-radio :label="false">{{ $t('uiAutomation.pageObject.method') }}</el-radio>
                    </el-radio-group>
                  </el-form-item>
                  <el-form-item :label="$t('uiAutomation.pageObject.order')">
                    <el-input-number v-model="selectedCanvasElement.order" @change="updateCanvasElement" />
                  </el-form-item>
                </el-form>

                <h4>{{ $t('uiAutomation.pageObject.elementInfo') }}</h4>
                <el-descriptions :column="1" border>
                  <el-descriptions-item :label="$t('uiAutomation.pageObject.elementName')">
                    {{ selectedCanvasElement.element.name }}
                  </el-descriptions-item>
                  <el-descriptions-item :label="$t('uiAutomation.pageObject.elementType')">
                    {{ getElementTypeText(selectedCanvasElement.element.element_type) }}
                  </el-descriptions-item>
                  <el-descriptions-item :label="$t('uiAutomation.pageObject.locator')">
                    {{ selectedCanvasElement.element.locator_value }}
                  </el-descriptions-item>
                </el-descriptions>
              </div>
              <div v-else class="no-selection">
                <el-empty :description="$t('uiAutomation.pageObject.selectElementToConfig')" />
              </div>
            </el-tab-pane>
          </el-tabs>
        </div>

        <div v-else class="no-page-object">
          <el-empty :description="$t('uiAutomation.pageObject.selectPageObjectToEdit')" />
        </div>
      </div>
    </div>

    <!-- 新增页面对象对话框 -->
    <el-dialog v-model="showCreateDialog" :title="$t('uiAutomation.pageObject.createPageObject')" width="600px" :close-on-click-modal="false">
      <el-form ref="createFormRef" :model="createForm" :rules="formRules" label-width="120px">
        <el-form-item :label="$t('uiAutomation.pageObject.pageObjectName')" prop="name">
          <el-input v-model="createForm.name" :placeholder="$t('uiAutomation.pageObject.rules.nameRequired')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.pageObject.className')" prop="class_name">
          <el-input v-model="createForm.class_name" :placeholder="$t('uiAutomation.pageObject.rules.classNameRequired')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.pageObject.urlPattern')">
          <el-input v-model="createForm.url_pattern" :placeholder="$t('uiAutomation.pageObject.urlPatternPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.common.description')">
          <el-input
            v-model="createForm.description"
            type="textarea"
            :placeholder="$t('uiAutomation.common.description')"
            :rows="3"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <span class="dialog-footer">
          <el-button @click="showCreateDialog = false">{{ $t('uiAutomation.common.cancel') }}</el-button>
          <el-button type="primary" @click="handleCreate">{{ $t('uiAutomation.common.confirm') }}</el-button>
        </span>
      </template>
    </el-dialog>

    <!-- 编辑页面对象对话框 -->
    <el-dialog v-model="showEditDialog" :title="$t('uiAutomation.pageObject.editPageObject')" width="600px" :close-on-click-modal="false">
      <el-form ref="editFormRef" :model="editForm" :rules="formRules" label-width="120px">
        <el-form-item :label="$t('uiAutomation.pageObject.pageObjectName')" prop="name">
          <el-input v-model="editForm.name" :placeholder="$t('uiAutomation.pageObject.rules.nameRequired')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.pageObject.className')" prop="class_name">
          <el-input v-model="editForm.class_name" :placeholder="$t('uiAutomation.pageObject.rules.classNameRequired')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.pageObject.urlPattern')">
          <el-input v-model="editForm.url_pattern" :placeholder="$t('uiAutomation.pageObject.urlPatternPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.common.description')">
          <el-input v-model="editForm.description" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showEditDialog = false">{{ $t('uiAutomation.common.cancel') }}</el-button>
        <el-button type="primary" @click="handleUpdate">{{ $t('uiAutomation.common.confirm') }}</el-button>
      </template>
    </el-dialog>

    <!-- 添加元素对话框 -->
    <el-dialog v-model="showAddElementDialog" :title="$t('uiAutomation.pageObject.addElementToPageObject')" width="600px">
      <el-form ref="addElementFormRef" :model="addElementForm" :rules="addElementRules" label-width="120px">
        <el-form-item :label="$t('uiAutomation.pageObject.selectElement')" prop="element_id">
          <el-select v-model="addElementForm.element_id" :placeholder="$t('uiAutomation.pageObject.selectElement')" filterable>
            <el-option
              v-for="element in availableElements"
              :key="element.id"
              :label="`${element.name} (${element.page || $t('uiAutomation.pageObject.uncategorized')})`"
              :value="element.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.pageObject.methodName')" prop="method_name">
          <el-input v-model="addElementForm.method_name" :placeholder="$t('uiAutomation.pageObject.rules.methodNameRequired')" />
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.pageObject.type')">
          <el-radio-group v-model="addElementForm.is_property">
            <el-radio :label="true">{{ $t('uiAutomation.pageObject.property') }}</el-radio>
            <el-radio :label="false">{{ $t('uiAutomation.pageObject.method') }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item :label="$t('uiAutomation.pageObject.order')">
          <el-input-number v-model="addElementForm.order" :min="0" />
        </el-form-item>
      </el-form>
      <template #footer>
        <span class="dialog-footer">
          <el-button @click="showAddElementDialog = false">{{ $t('uiAutomation.common.cancel') }}</el-button>
          <el-button type="primary" @click="handleAddElement">{{ $t('uiAutomation.common.confirm') }}</el-button>
        </span>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Plus, Search, Edit, Delete, Document,
  Operation, Folder, Warning
} from '@element-plus/icons-vue'

import {
  getUiProjects,
  getPageObjects,
  createPageObject,
  updatePageObject,
  deletePageObject as deletePageObjectAPI,
  generatePageObjectCode,
  getPageObjectElements,
  createPageObjectElement,
  updatePageObjectElement,
  deletePageObjectElement,
  getElements
} from '@/api/ui_automation'
import { loadUiProjectOptions } from '@/utils/ui-project-context.mjs'
import { fetchAllApiPages } from '@/utils/api-test-case-pagination.mjs'

const { t } = useI18n()

// 响应式数据
const projects = ref([])
const projectsLoadError = ref(false)
const projectId = ref('')
const pageObjects = ref([])
const pageObjectsLoading = ref(false)
const pageObjectsLoadError = ref(false)
const selectedPageObject = ref(null)
const selectedCanvasElement = ref(null)
const pageObjectElements = ref([])
const pageObjectElementsLoading = ref(false)
const pageObjectElementsError = ref(false)
const availableElements = ref([])
const availableElementsLoading = ref(false)
const availableElementsLoadError = ref(false)
let projectGeneration = 0
let pageObjectsRequestId = 0
let availableElementsRequestId = 0
let pageObjectElementsRequestId = 0
let codeRequestId = 0
let editProjectId = null
const isPageObjectInProject = pageObject => {
  if (!projectId.value || !pageObject) return false
  const listed = pageObjects.value.find(item => String(item.id) === String(pageObject.id))
  if (!listed) return false
  const objectProject = pageObject?.project?.id ?? pageObject?.project_id ?? pageObject?.project
  const listedProject = listed?.project?.id ?? listed?.project_id ?? listed?.project
  return [objectProject, listedProject].every(value => value == null || String(value) === String(projectId.value))
}
const isSelectedPageObject = (pageObject, project = projectId.value) => Boolean(
  pageObject && String(projectId.value) === String(project)
  && String(selectedPageObject.value?.id) === String(pageObject.id)
  && isPageObjectInProject(pageObject)
)
const searchText = ref('')
const elementFilter = ref('')
const generatedCode = ref('')
const codeLanguage = ref('javascript')
const activeTab = ref('design')

// 对话框控制
const showCreateDialog = ref(false)
const showEditDialog = ref(false)
const showAddElementDialog = ref(false)

// 表单数据
const createForm = reactive({
  project: '',
  name: '',
  class_name: '',
  url_pattern: '',
  description: ''
})

const addElementForm = reactive({
  element_id: '',
  method_name: '',
  is_property: true,
  order: 0
})

// 表单引用
const createFormRef = ref(null)
const editFormRef = ref(null)
const addElementFormRef = ref(null)
const editPageObjectId = ref(null)

const editForm = reactive({
  name: '',
  class_name: '',
  url_pattern: '',
  description: ''
})

// 表单验证规则 - 使用computed使其响应式
const formRules = computed(() => ({
  name: [
    { required: true, message: t('uiAutomation.pageObject.rules.nameRequired'), trigger: 'blur' }
  ],
  class_name: [
    { required: true, message: t('uiAutomation.pageObject.rules.classNameRequired'), trigger: 'blur' },
    { pattern: /^[A-Z][a-zA-Z0-9]*$/, message: t('uiAutomation.pageObject.rules.classNamePattern'), trigger: 'blur' }
  ]
}))

const addElementRules = computed(() => ({
  element_id: [
    { required: true, message: t('uiAutomation.pageObject.rules.elementRequired'), trigger: 'change' }
  ],
  method_name: [
    { required: true, message: t('uiAutomation.pageObject.rules.methodNameRequired'), trigger: 'blur' },
    { pattern: /^[a-zA-Z_][a-zA-Z0-9_]*$/, message: t('uiAutomation.pageObject.rules.methodNamePattern'), trigger: 'blur' }
  ]
}))

// 计算属性
const filteredPageObjects = computed(() => {
  if (!searchText.value) return pageObjects.value
  return pageObjects.value.filter(po =>
    po.name.includes(searchText.value) ||
    po.class_name.includes(searchText.value) ||
    (po.description && po.description.includes(searchText.value))
  )
})

const filteredElements = computed(() => {
  if (!elementFilter.value) return availableElements.value
  return availableElements.value.filter(element =>
    element.name.includes(elementFilter.value) ||
    (element.page && element.page.includes(elementFilter.value))
  )
})

// 方法定义
const loadProjects = async () => {
  try {
    projects.value = await loadUiProjectOptions(getUiProjects)
    projectsLoadError.value = false
  } catch (error) {
    projectsLoadError.value = true
    ElMessage.error(t('uiAutomation.pageObject.messages.loadProjectsFailed'))
    console.error('获取项目列表失败:', error)
  }
}

const loadPageObjects = async () => {
  const requestId = ++pageObjectsRequestId
  const project = projectId.value
  const generation = projectGeneration
  const isCurrent = () => requestId === pageObjectsRequestId
    && generation === projectGeneration
    && String(projectId.value) === String(project)
  pageObjects.value = []
  selectedPageObject.value = null
  selectedCanvasElement.value = null
  pageObjectElements.value = []
  pageObjectElementsError.value = false
  pageObjectElementsLoading.value = false
  pageObjectElementsRequestId += 1
  codeRequestId += 1
  generatedCode.value = ''
  pageObjectsLoadError.value = false
  if (!project) {
    pageObjectsLoading.value = false
    return
  }

  pageObjectsLoading.value = true
  try {
    const rows = await fetchAllApiPages((_url, { params }) => getPageObjects(params),
      '/ui-automation/page-objects/', { project }, { pageSize: 20, isActive: isCurrent })
    if (isCurrent()) pageObjects.value = rows
  } catch (error) {
    if (!isCurrent()) return
    pageObjectsLoadError.value = true
    pageObjects.value = []
    console.error('获取页面对象列表失败:', error)
  } finally {
    if (isCurrent()) pageObjectsLoading.value = false
  }
}

const loadAvailableElements = async () => {
  const requestId = ++availableElementsRequestId
  const project = projectId.value
  const generation = projectGeneration
  const pageSize = 100
  const isCurrent = () => requestId === availableElementsRequestId
    && generation === projectGeneration
    && String(projectId.value) === String(project)
  availableElements.value = []
  availableElementsLoadError.value = false
  if (!project) {
    availableElementsLoading.value = false
    return
  }

  availableElementsLoading.value = true
  try {
    const rows = await fetchAllApiPages((_url, { params }) => getElements(params),
      '/ui-automation/elements/', { project }, { pageSize, isActive: isCurrent })
    if (isCurrent()) availableElements.value = rows
  } catch (error) {
    if (!isCurrent()) return
    availableElementsLoadError.value = true
    availableElements.value = []
    console.error('获取可用元素失败:', error)
  } finally {
    if (isCurrent()) availableElementsLoading.value = false
  }
}

const onProjectChange = () => {
  projectGeneration += 1
  pageObjectsRequestId += 1
  availableElementsRequestId += 1
  pageObjectElementsRequestId += 1
  codeRequestId += 1
  pageObjects.value = []
  availableElements.value = []
  pageObjectElements.value = []
  selectedPageObject.value = null
  selectedCanvasElement.value = null
  generatedCode.value = ''
  pageObjectsLoadError.value = false
  availableElementsLoadError.value = false
  pageObjectElementsError.value = false
  pageObjectsLoading.value = false
  availableElementsLoading.value = false
  pageObjectElementsLoading.value = false
  createForm.project = projectId.value
  return Promise.all([loadPageObjects(), loadAvailableElements()])
}

const selectPageObject = async pageObject => {
  if (!isPageObjectInProject(pageObject)) return
  const requestId = ++pageObjectElementsRequestId
  codeRequestId += 1
  generatedCode.value = ''
  const project = projectId.value
  const generation = projectGeneration
  const selected = { ...pageObject }
  const isCurrent = () => requestId === pageObjectElementsRequestId
    && generation === projectGeneration
    && isSelectedPageObject(selected, project)
  selectedPageObject.value = selected
  selectedCanvasElement.value = null
  pageObjectElements.value = []
  pageObjectElementsError.value = false
  pageObjectElementsLoading.value = true
  try {
    const response = await getPageObjectElements(selected.id)
    if (!isCurrent()) return
    const body = response.data || {}
    pageObjectElements.value = Array.isArray(body.results) ? body.results : (Array.isArray(body) ? body : [])
  } catch (error) {
    if (!isCurrent()) return
    console.error('获取页面对象元素失败:', error)
    pageObjectElements.value = []
    pageObjectElementsError.value = true
  } finally {
    if (isCurrent()) pageObjectElementsLoading.value = false
  }
}

const selectCanvasElement = (poElement) => {
  selectedCanvasElement.value = poElement
}

const handleDragStart = (event, element) => {
  event.dataTransfer.setData('element', JSON.stringify(element))
}

const handleDrop = (event) => {
  event.preventDefault()
  if (!selectedPageObject.value) {
    ElMessage.warning(t('uiAutomation.pageObject.messages.selectPageObjectFirst'))
    return
  }

  const elementData = JSON.parse(event.dataTransfer.getData('element'))

  // 检查元素是否已经存在
  const exists = pageObjectElements.value.some(pe => pe.element.id === elementData.id)
  if (exists) {
    ElMessage.warning(t('uiAutomation.pageObject.messages.elementAlreadyExists'))
    return
  }

  // 自动生成方法名称
  const methodName = elementData.name.replace(/[\s\-]/g, '')
    .replace(/^./, elementData.name.charAt(0).toLowerCase())

  // 添加元素到页面对象
  addElementToPageObjectFn({
    element_id: elementData.id,
    method_name: methodName,
    is_property: true,
    order: pageObjectElements.value.length
  })
}

const addElementToPageObjectFn = async elementData => {
  const pageObject = selectedPageObject.value && { ...selectedPageObject.value }
  const project = projectId.value
  const generation = projectGeneration
  const selectionRequestId = pageObjectElementsRequestId
  const element = availableElements.value.find(item => String(item.id) === String(elementData.element_id))
  if (!pageObject || !isSelectedPageObject(pageObject, project) || !element || pageObjectElementsError.value || pageObjectElementsLoading.value) return
  try {
    await createPageObjectElement({ page_object_id: pageObject.id, ...elementData })
    if (generation !== projectGeneration || selectionRequestId !== pageObjectElementsRequestId || !isSelectedPageObject(pageObject, project)) return
    await selectPageObject(pageObject)
    if (generation === projectGeneration && selectionRequestId + 1 === pageObjectElementsRequestId && isSelectedPageObject(pageObject, project)) {
      ElMessage.success(t('uiAutomation.pageObject.messages.addElementSuccess'))
    }
  } catch (error) {
    if (generation === projectGeneration && selectionRequestId === pageObjectElementsRequestId && isSelectedPageObject(pageObject, project)) {
      console.error('添加元素失败:', error)
      ElMessage.error(t('uiAutomation.pageObject.messages.addElementFailed'))
    }
  }
}

const editCanvasElement = poElement => {
  if (!selectedPageObject.value || pageObjectElementsLoading.value || pageObjectElementsError.value) return
  selectedCanvasElement.value = poElement
  activeTab.value = 'properties'
}

const updateCanvasElement = async () => {
  const pageObject = selectedPageObject.value && { ...selectedPageObject.value }
  const selectedElement = selectedCanvasElement.value && { ...selectedCanvasElement.value }
  const project = projectId.value
  const generation = projectGeneration
  const selectionRequestId = pageObjectElementsRequestId
  if (!selectedElement || !isSelectedPageObject(pageObject, project) || pageObjectElementsLoading.value) return
  const payload = {
    method_name: selectedElement.method_name,
    is_property: selectedElement.is_property,
    order: selectedElement.order,
  }
  try {
    await updatePageObjectElement(selectedElement.id, payload)
    if (generation === projectGeneration && selectionRequestId === pageObjectElementsRequestId && isSelectedPageObject(pageObject, project)
      && String(selectedCanvasElement.value?.id) === String(selectedElement.id)) {
      ElMessage.success(t('uiAutomation.pageObject.messages.updateConfigSuccess'))
    }
  } catch (error) {
    if (generation === projectGeneration && selectionRequestId === pageObjectElementsRequestId && isSelectedPageObject(pageObject, project)
      && String(selectedCanvasElement.value?.id) === String(selectedElement.id)) {
      console.error('更新元素配置失败:', error)
      ElMessage.error(t('uiAutomation.pageObject.messages.updateConfigFailed'))
    }
  }
}

const removeCanvasElement = async elementId => {
  const pageObject = selectedPageObject.value && { ...selectedPageObject.value }
  const project = projectId.value
  const generation = projectGeneration
  const selectionRequestId = pageObjectElementsRequestId
  const relation = pageObjectElements.value.find(item => String(item.id) === String(elementId))
  if (!relation || !isSelectedPageObject(pageObject, project)) return
  try {
    await ElMessageBox.confirm(
      t('uiAutomation.pageObject.messages.removeElementConfirm'),
      t('uiAutomation.pageObject.messages.confirmRemove'),
      {
        confirmButtonText: t('uiAutomation.common.confirm'),
        cancelButtonText: t('uiAutomation.common.cancel'),
        type: 'warning'
      }
    )
    if (generation !== projectGeneration || selectionRequestId !== pageObjectElementsRequestId || !isSelectedPageObject(pageObject, project)
      || !pageObjectElements.value.some(item => String(item.id) === String(elementId))) return

    await deletePageObjectElement(elementId)
    if (generation !== projectGeneration || selectionRequestId !== pageObjectElementsRequestId || !isSelectedPageObject(pageObject, project)) return
    if (String(selectedCanvasElement.value?.id) === String(elementId)) selectedCanvasElement.value = null
    await selectPageObject(pageObject)
    if (generation === projectGeneration && selectionRequestId + 1 === pageObjectElementsRequestId && isSelectedPageObject(pageObject, project)) {
      ElMessage.success(t('uiAutomation.pageObject.messages.removeElementSuccess'))
    }
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    if (generation === projectGeneration && selectionRequestId === pageObjectElementsRequestId && isSelectedPageObject(pageObject, project)) {
      console.error('移除元素失败:', error)
      ElMessage.error(t('uiAutomation.pageObject.messages.removeElementFailed'))
    }
  }
}

const generateCode = async () => {
  const pageObject = selectedPageObject.value && { ...selectedPageObject.value }
  const project = projectId.value
  const generation = projectGeneration
  const selectionRequestId = pageObjectElementsRequestId
  const requestId = ++codeRequestId
  if (!isSelectedPageObject(pageObject, project)) {
    ElMessage.warning(t('uiAutomation.pageObject.messages.selectPageObjectFirst'))
    return
  }
  const language = codeLanguage.value
  try {
    const response = await generatePageObjectCode(pageObject.id, {
      language,
      framework: 'playwright',
      include_comments: true
    })
    if (requestId !== codeRequestId || generation !== projectGeneration || selectionRequestId !== pageObjectElementsRequestId || !isSelectedPageObject(pageObject, project)) return
    generatedCode.value = response.data.code
    activeTab.value = 'code'
    ElMessage.success(t('uiAutomation.pageObject.messages.generateCodeSuccess'))
  } catch (error) {
    if (requestId === codeRequestId && generation === projectGeneration && selectionRequestId === pageObjectElementsRequestId && isSelectedPageObject(pageObject, project)) {
      console.error('生成代码失败:', error)
      ElMessage.error(t('uiAutomation.pageObject.messages.generateCodeFailed'))
    }
  }
}

const copyCode = () => {
  if (!generatedCode.value) {
    ElMessage.warning(t('uiAutomation.pageObject.messages.noCodeToCopy'))
    return
  }

  navigator.clipboard.writeText(generatedCode.value).then(() => {
    ElMessage.success(t('uiAutomation.pageObject.messages.codeCopied'))
  }).catch(() => {
    ElMessage.error(t('uiAutomation.pageObject.messages.copyFailed'))
  })
}

const editPageObject = pageObject => {
  if (!isPageObjectInProject(pageObject) || pageObjectsLoading.value) return
  editPageObjectId.value = pageObject.id
  editProjectId = projectId.value
  Object.assign(editForm, {
    name: pageObject.name,
    class_name: pageObject.class_name,
    url_pattern: pageObject.url_pattern || '',
    description: pageObject.description || ''
  })
  showEditDialog.value = true
}

const handleUpdate = async () => {
  const id = editPageObjectId.value
  const project = editProjectId
  const generation = projectGeneration
  if (id == null || String(projectId.value) !== String(project) || !editFormRef.value) return
  const valid = await editFormRef.value.validate()
  if (!valid || generation !== projectGeneration || String(projectId.value) !== String(project)
    || String(editPageObjectId.value) !== String(id)) return
  const payload = { ...editForm }

  try {
    await updatePageObject(id, payload)
    if (generation !== projectGeneration || String(projectId.value) !== String(project)
      || String(editPageObjectId.value) !== String(id)) return
    ElMessage.success(t('uiAutomation.pageObject.messages.updatePageObjectSuccess'))
    showEditDialog.value = false
    const selectedPageObjectId = selectedPageObject.value?.id
    await loadPageObjects()
    if (generation !== projectGeneration || String(projectId.value) !== String(project)) return
    const updatedPageObject = pageObjects.value.find(item => String(item.id) === String(id))
    if (updatedPageObject && String(selectedPageObjectId) === String(id)) await selectPageObject(updatedPageObject)
  } catch (error) {
    if (generation === projectGeneration && String(projectId.value) === String(project)) {
      console.error('更新页面对象失败:', error)
      ElMessage.error(t('uiAutomation.pageObject.messages.updatePageObjectFailed'))
    }
  }
}

const deletePageObject = async pageObjectOrId => {
  const pageObject = typeof pageObjectOrId === 'object'
    ? { ...pageObjectOrId }
    : pageObjects.value.find(item => String(item.id) === String(pageObjectOrId))
  const project = projectId.value
  const generation = projectGeneration
  if (!pageObject || !isPageObjectInProject(pageObject) || pageObjectsLoading.value) return
  const id = pageObject.id
  try {
    await ElMessageBox.confirm(
      t('uiAutomation.pageObject.messages.deletePageObjectConfirm'),
      t('uiAutomation.pageObject.messages.confirmDelete'),
      {
        confirmButtonText: t('uiAutomation.common.confirm'),
        cancelButtonText: t('uiAutomation.common.cancel'),
        type: 'warning'
      }
    )
    if (generation !== projectGeneration || String(projectId.value) !== String(project)
      || !pageObjects.value.some(item => String(item.id) === String(id))) return

    await deletePageObjectAPI(id)
    if (generation !== projectGeneration || String(projectId.value) !== String(project)) return
    if (String(selectedPageObject.value?.id) === String(id)) {
      pageObjectElementsRequestId += 1
      selectedPageObject.value = null
      selectedCanvasElement.value = null
      pageObjectElements.value = []
      pageObjectElementsError.value = false
      pageObjectElementsLoading.value = false
    }
    await loadPageObjects()
    if (generation === projectGeneration && String(projectId.value) === String(project)) {
      ElMessage.success(t('uiAutomation.pageObject.messages.deletePageObjectSuccess'))
    }
  } catch (error) {
    if (error === 'cancel' || error === 'close') return
    if (generation === projectGeneration && String(projectId.value) === String(project)) {
      console.error('删除页面对象失败:', error)
      ElMessage.error(t('uiAutomation.pageObject.messages.deletePageObjectFailed'))
    }
  }
}

const handleCreate = async () => {
  const project = projectId.value
  const generation = projectGeneration
  if (!project || !createFormRef.value) return
  const validate = await createFormRef.value.validate()
  if (!validate || generation !== projectGeneration || String(projectId.value) !== String(project)) return
  const payload = { ...createForm, project }

  try {
    await createPageObject(payload)
    if (generation !== projectGeneration || String(projectId.value) !== String(project)) return
    ElMessage.success(t('uiAutomation.pageObject.messages.createPageObjectSuccess'))
    showCreateDialog.value = false
    Object.assign(createForm, { name: '', class_name: '', url_pattern: '', description: '' })
    await loadPageObjects()
  } catch (error) {
    if (generation === projectGeneration && String(projectId.value) === String(project)) {
      console.error('创建页面对象失败:', error)
      ElMessage.error(t('uiAutomation.pageObject.messages.createPageObjectFailed'))
    }
  }
}

const handleAddElement = async () => {
  const pageObject = selectedPageObject.value && { ...selectedPageObject.value }
  const project = projectId.value
  const generation = projectGeneration
  const selectionRequestId = pageObjectElementsRequestId
  if (!isSelectedPageObject(pageObject, project) || !addElementFormRef.value || availableElementsLoadError.value) return
  const validate = await addElementFormRef.value.validate()
  if (!validate || generation !== projectGeneration || selectionRequestId !== pageObjectElementsRequestId
    || !isSelectedPageObject(pageObject, project)) return
  const payload = { page_object_id: pageObject.id, ...addElementForm }
  if (!availableElements.value.some(item => String(item.id) === String(payload.element_id))) return

  try {
    await createPageObjectElement(payload)
    if (generation !== projectGeneration || selectionRequestId !== pageObjectElementsRequestId
      || !isSelectedPageObject(pageObject, project)) return
    ElMessage.success(t('uiAutomation.pageObject.messages.addElementSuccess'))
    showAddElementDialog.value = false
    Object.assign(addElementForm, { element_id: '', method_name: '', is_property: true, order: 0 })
    await selectPageObject(pageObject)
  } catch (error) {
    if (generation === projectGeneration && selectionRequestId === pageObjectElementsRequestId
      && isSelectedPageObject(pageObject, project)) {
      console.error('添加元素失败:', error)
      ElMessage.error(t('uiAutomation.pageObject.messages.addElementFailed'))
    }
  }
}

// 辅助方法
const getElementIcon = (elementType) => {
  switch (elementType) {
    case 'BUTTON': return Operation
    case 'INPUT': return Edit
    case 'DROPDOWN': return Folder
    default: return Operation
  }
}

const getElementTypeTag = (type) => {
  const typeMap = {
    'BUTTON': 'primary',
    'INPUT': 'success',
    'LINK': 'info',
    'DROPDOWN': 'warning'
  }
  return typeMap[type] || 'default'
}

const getElementTypeText = (type) => {
  const typeMap = {
    'BUTTON': t('uiAutomation.element.elementTypes.button'),
    'INPUT': t('uiAutomation.element.elementTypes.input'),
    'LINK': t('uiAutomation.element.elementTypes.link'),
    'DROPDOWN': t('uiAutomation.element.elementTypes.dropdown'),
    'CHECKBOX': t('uiAutomation.element.elementTypes.checkbox'),
    'RADIO': t('uiAutomation.element.elementTypes.radio'),
    'TEXT': t('uiAutomation.element.elementTypes.text'),
    'IMAGE': t('uiAutomation.element.elementTypes.image'),
    'CONTAINER': t('uiAutomation.element.elementTypes.container'),
    'TABLE': t('uiAutomation.element.elementTypes.table'),
    'FORM': t('uiAutomation.element.elementTypes.form'),
    'MODAL': t('uiAutomation.element.elementTypes.modal')
  }
  return typeMap[type] || type
}

// 组件挂载
onMounted(async () => {
  await loadProjects()

  if (projects.value.length > 0) {
    projectId.value = projects.value[0].id
    await onProjectChange()
  }
})
</script>

<style scoped>
.page-object-manager {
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
  display: flex;
  overflow: hidden;
}

.left-panel {
  width: 350px;
  border-right: 1px solid #e6e6e6;
  display: flex;
  flex-direction: column;
}

.right-panel {
  flex: 1;
  display: flex;
  flex-direction: column;
}

.panel-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 15px 20px;
  border-bottom: 1px solid #e6e6e6;
  background-color: #fafafa;
}

.page-object-list {
  flex: 1;
  overflow-y: auto;
  padding: 10px;
}

.page-object-item {
  border: 1px solid #e6e6e6;
  border-radius: 6px;
  padding: 15px;
  margin-bottom: 10px;
  cursor: pointer;
  transition: all 0.3s;
}

.page-object-item:hover {
  border-color: #409eff;
  box-shadow: 0 2px 8px rgba(64, 158, 255, 0.2);
}

.page-object-item.active {
  border-color: #409eff;
  background-color: #f0f8ff;
}

.item-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}

.item-header h4 {
  margin: 0;
  font-size: 16px;
}

.item-actions {
  display: flex;
  gap: 5px;
}

.item-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8px;
}

.class-name {
  font-family: monospace;
  background-color: #f5f5f5;
  padding: 2px 6px;
  border-radius: 3px;
  font-size: 12px;
}

.item-description {
  font-size: 12px;
  color: #666;
  line-height: 1.4;
}

.page-object-detail {
  flex: 1;
  display: flex;
  flex-direction: column;
}

.detail-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 15px 20px;
  border-bottom: 1px solid #e6e6e6;
  background-color: #fafafa;
}

.design-area {
  display: flex;
  height: 100%;
}

.element-library {
  width: 250px;
  border-right: 1px solid #e6e6e6;
  padding: 15px;
  overflow-y: auto;
}

.element-library h4 {
  margin: 0 0 15px 0;
}

.element-list {
  max-height: 400px;
  overflow-y: auto;
}

.element-item {
  display: flex;
  align-items: center;
  padding: 8px;
  border: 1px solid #e6e6e6;
  border-radius: 4px;
  margin-bottom: 8px;
  cursor: grab;
  transition: all 0.3s;
}

.element-item:hover {
  border-color: #409eff;
  background-color: #f0f8ff;
}

.element-item:active {
  cursor: grabbing;
}

.element-icon {
  margin-right: 8px;
  font-size: 16px;
}

.element-name {
  flex: 1;
  margin-right: 8px;
  font-size: 14px;
}

.design-canvas {
  flex: 1;
  padding: 15px;
  overflow-y: auto;
}

.design-canvas h4 {
  margin: 0 0 15px 0;
}

.canvas-drop-zone {
  min-height: 300px;
  border: 2px dashed #ccc;
  border-radius: 6px;
  padding: 20px;
}

.empty-canvas {
  height: 200px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.element-canvas {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
  gap: 15px;
}

.canvas-element {
  border: 1px solid #e6e6e6;
  border-radius: 6px;
  padding: 12px;
  cursor: pointer;
  transition: all 0.3s;
}

.canvas-element:hover {
  border-color: #409eff;
  box-shadow: 0 2px 8px rgba(64, 158, 255, 0.2);
}

.element-header {
  display: flex;
  align-items: center;
  margin-bottom: 8px;
}

.method-name {
  flex: 1;
  margin-left: 8px;
  font-weight: bold;
}

.element-actions {
  display: flex;
  gap: 5px;
}

.element-meta {
  display: flex;
  justify-content: space-between;
  align-items: center;
  font-size: 12px;
  color: #666;
}

.code-preview {
  padding: 20px;
}

.code-controls {
  display: flex;
  gap: 10px;
  margin-bottom: 15px;
}

.code-display {
  height: 500px;
}

.code-textarea {
  font-family: 'Monaco', 'Menlo', 'Ubuntu Mono', monospace;
  font-size: 14px;
}

.properties-panel {
  padding: 20px;
}

.properties-panel h4 {
  margin: 0 0 15px 0;
  color: #333;
}

.no-page-object,
.no-selection {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}
</style>
