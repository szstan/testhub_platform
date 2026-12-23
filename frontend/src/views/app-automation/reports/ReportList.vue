<template>
  <div class="report-list">
    <el-alert v-if="projectLoadError" :title="$t('appAutomation.report.messages.loadProjectsFailed')" type="error" show-icon :closable="false" class="load-error">
      <template #default>
        <el-button type="primary" link :loading="projectLoading" @click="loadProjects">{{ $t('appAutomation.report.messages.retryLoad') }}</el-button>
      </template>
    </el-alert>
    <!-- Tab 切换 -->
    <el-tabs v-model="activeTab" @tab-change="onTabChange">
      <!-- ==================== 套件报告 ==================== -->
      <el-tab-pane :label="$t('appAutomation.report.suiteReport')" name="suite">
        <!-- 统计 -->
        <div class="stats-row">
          <el-card v-for="stat in suiteStatsCards" :key="stat.label" class="stat-card" shadow="hover">
            <div class="stat-content">
              <div class="stat-number" :style="{ color: stat.color }">{{ stat.value }}</div>
              <div class="stat-label">{{ stat.label }}</div>
            </div>
          </el-card>
        </div>

        <!-- 筛选 -->
        <div class="filters">
          <el-row :gutter="20">
            <el-col :span="4">
              <el-select v-model="suiteProjectFilter" :placeholder="$t('appAutomation.report.allProjects')" clearable filterable @change="searchSuiteReports">
                <el-option v-for="p in projectList" :key="p.id" :label="p.name" :value="p.id" />
              </el-select>
            </el-col>
            <el-col :span="6">
              <el-input v-model="suiteSearch" :placeholder="$t('appAutomation.report.searchSuiteName')" clearable @clear="searchSuiteReports" @keyup.enter="searchSuiteReports">
                <template #prefix><el-icon><Search /></el-icon></template>
              </el-input>
            </el-col>
            <el-col :span="5">
              <el-select v-model="suiteStatusFilter" :placeholder="$t('appAutomation.report.executionStatus')" @change="searchSuiteReports">
                <el-option :label="$t('appAutomation.report.terminalOnly')" value="terminal" />
                <el-option :label="$t('appAutomation.common.all')" value="all" />
                <el-option :label="$t('appAutomation.status.completed')" value="completed" />
                <el-option :label="$t('appAutomation.report.executionError')" value="error" />
                <el-option :label="$t('appAutomation.status.passed')" value="outcome:passed" />
                <el-option :label="$t('appAutomation.status.failed')" value="outcome:failed" />
              </el-select>
            </el-col>
            <el-col :span="6">
              <el-button type="primary" @click="searchSuiteReports"><el-icon><Search /></el-icon>{{ $t('appAutomation.common.query') }}</el-button>
              <el-button @click="resetSuiteFilters">{{ $t('appAutomation.common.reset') }}</el-button>
            </el-col>
          </el-row>
        </div>

        <el-alert v-if="suiteLoadError" :title="$t('appAutomation.report.messages.loadSuiteFailed')" type="error" show-icon :closable="false" class="load-error">
          <template #default>
            <el-button type="primary" link :loading="suiteLoading" @click="loadSuiteReports">{{ $t('appAutomation.report.messages.retryLoad') }}</el-button>
          </template>
        </el-alert>
        <!-- 套件报告列表 -->
        <el-table :data="suiteReports" v-loading="suiteLoading" border stripe>
          <el-table-column prop="name" :label="$t('appAutomation.report.suiteName')" min-width="140" show-overflow-tooltip />
          <el-table-column prop="description" :label="$t('appAutomation.common.description')" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.description || '-' }}</template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.executionStatus')" min-width="90">
            <template #default="{ row }">
              <el-tag :type="getSuiteDisplayStatus(row).type" size="small">
                {{ getSuiteDisplayStatus(row).text }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.casePassRate')" min-width="140">
            <template #default="{ row }">
              <el-progress
                v-if="row.test_case_count > 0"
                :percentage="getSuitePassRate(row)"
                :color="getPassRateColor(getSuitePassRate(row))"
                :stroke-width="16"
                :text-inside="true"
              />
              <span v-else style="color:#909399">{{ $t('appAutomation.report.noCases') }}</span>
            </template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.caseStatistics')" min-width="180">
            <template #default="{ row }">
              <div class="step-stats">
                <span style="color:#67c23a">{{ $t('appAutomation.status.passed') }} {{ row.passed_count || 0 }}</span>
                <el-divider direction="vertical" />
                <span style="color:#f56c6c">{{ $t('appAutomation.status.failed') }} {{ row.failed_count || 0 }}</span>
                <el-divider direction="vertical" />
                <span>{{ $t('appAutomation.report.total') }} {{ row.test_case_count || 0 }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.creator')" min-width="80">
            <template #default="{ row }">{{ row.created_by_name || '-' }}</template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.lastExecution')" min-width="150">
            <template #default="{ row }">{{ formatDateTime(row.last_run_at) }}</template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.common.operation')" min-width="200">
            <template #default="{ row }">
              <el-button type="primary" link size="small" @click="viewSuiteDetail(row)">{{ $t('appAutomation.common.details') }}</el-button>
              <el-button type="success" link size="small" @click="viewSuiteExecutions(row)">{{ $t('appAutomation.report.executionRecords') }}</el-button>
              <el-button type="success" link size="small" @click="viewSuiteAllureReport(row)">{{ $t('appAutomation.report.allureReport') }}</el-button>
              <el-button type="danger" link size="small" @click="deleteSuiteReport(row)">{{ $t('appAutomation.common.delete') }}</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div class="pagination">
          <el-pagination
            v-model:current-page="suitePagination.current"
            v-model:page-size="suitePagination.size"
            :total="suitePagination.total"
            :page-sizes="[10, 20, 50]"
            layout="total, sizes, prev, pager, next"
            @size-change="loadSuiteReports"
            @current-change="loadSuiteReports"
          />
        </div>
      </el-tab-pane>

      <!-- ==================== 用例报告 ==================== -->
      <el-tab-pane :label="$t('appAutomation.report.caseReport')" name="case">
        <!-- 统计 -->
        <div class="stats-row">
          <el-card v-for="stat in caseStatsCards" :key="stat.label" class="stat-card" shadow="hover">
            <div class="stat-content">
              <div class="stat-number" :style="{ color: stat.color }">{{ stat.value }}</div>
              <div class="stat-label">{{ stat.label }}</div>
            </div>
          </el-card>
        </div>

        <!-- 筛选 -->
        <div class="filters">
          <el-row :gutter="20">
            <el-col :span="4">
              <el-select v-model="caseProjectFilter" :placeholder="$t('appAutomation.report.allProjects')" clearable filterable @change="searchCaseReports">
                <el-option v-for="p in projectList" :key="p.id" :label="p.name" :value="p.id" />
              </el-select>
            </el-col>
            <el-col :span="6">
              <el-input v-model="caseSearch" :placeholder="$t('appAutomation.report.searchCaseDevice')" clearable @clear="searchCaseReports" @keyup.enter="searchCaseReports">
                <template #prefix><el-icon><Search /></el-icon></template>
              </el-input>
            </el-col>
            <el-col :span="4">
              <el-select v-model="caseStatusFilter" :placeholder="$t('appAutomation.report.executionStatus')" @change="searchCaseReports">
                <el-option :label="$t('appAutomation.report.terminalOnly')" value="terminal" />
                <el-option :label="$t('appAutomation.common.all')" value="all" />
                <el-option :label="$t('appAutomation.status.completed')" value="completed" />
                <el-option :label="$t('appAutomation.report.executionError')" value="error" />
                <el-option :label="$t('appAutomation.status.stopped')" value="stopped" />
                <el-option :label="$t('appAutomation.status.passed')" value="outcome:passed" />
                <el-option :label="$t('appAutomation.status.failed')" value="outcome:failed" />
              </el-select>
            </el-col>
            <el-col :span="6">
              <el-button type="primary" @click="searchCaseReports"><el-icon><Search /></el-icon>{{ $t('appAutomation.common.query') }}</el-button>
              <el-button @click="resetCaseFilters">{{ $t('appAutomation.common.reset') }}</el-button>
            </el-col>
          </el-row>
        </div>

        <el-alert v-if="caseLoadError" :title="$t('appAutomation.report.messages.loadCaseFailed')" type="error" show-icon :closable="false" class="load-error">
          <template #default>
            <el-button type="primary" link :loading="caseLoading" @click="loadCaseReports">{{ $t('appAutomation.report.messages.retryLoad') }}</el-button>
          </template>
        </el-alert>
        <!-- 用例报告列表 -->
        <el-table :data="caseReports" v-loading="caseLoading" border stripe>
          <el-table-column :label="$t('appAutomation.report.testCase')" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.case_name || '-' }}</template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.device')" min-width="100">
            <template #default="{ row }">{{ row.device_name || '-' }}</template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.common.status')" min-width="80">
            <template #default="{ row }">
              <el-tag :type="getDisplayStatus(row.status, row.result).type" size="small">
                {{ getDisplayStatus(row.status, row.result).text }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.stepPassRate')" min-width="140">
            <template #default="{ row }">
              <el-progress
                v-if="row.result !== 'unverified'"
                :percentage="row.pass_rate || 0"
                :color="getPassRateColor(row.pass_rate)"
                :stroke-width="16"
                :text-inside="true"
              />
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.stepStatistics')" min-width="180">
            <template #default="{ row }">
              <div class="step-stats">
                <span style="color:#67c23a">{{ $t('appAutomation.status.passed') }} {{ row.passed_steps || 0 }}</span>
                <el-divider direction="vertical" />
                <span style="color:#f56c6c">{{ $t('appAutomation.status.failed') }} {{ row.failed_steps || 0 }}</span>
                <el-divider direction="vertical" />
                <span>{{ $t('appAutomation.report.total') }} {{ row.total_steps || 0 }}</span>
              </div>
            </template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.duration')" min-width="80">
            <template #default="{ row }">{{ formatDuration(row.duration) }}</template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.executor')" min-width="80">
            <template #default="{ row }">{{ row.user_name || '-' }}</template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.report.executionTime')" min-width="150">
            <template #default="{ row }">{{ formatDateTime(row.started_at) }}</template>
          </el-table-column>
          <el-table-column :label="$t('appAutomation.common.operation')" min-width="150">
            <template #default="{ row }">
              <el-button type="primary" link size="small" @click="viewCaseDetail(row)">{{ $t('appAutomation.common.details') }}</el-button>
              <el-button v-if="row.report_access_token" type="success" link size="small" @click="viewAllureReport(row)">{{ $t('appAutomation.report.allureReport') }}</el-button>
              <el-button type="danger" link size="small" @click="deleteCaseReport(row)">{{ $t('appAutomation.common.delete') }}</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div class="pagination">
          <el-pagination
            v-model:current-page="casePagination.current"
            v-model:page-size="casePagination.size"
            :total="casePagination.total"
            :page-sizes="[10, 20, 50, 100]"
            layout="total, sizes, prev, pager, next"
            @size-change="loadCaseReports"
            @current-change="loadCaseReports"
          />
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- ==================== 套件详情弹窗 ==================== -->
    <el-dialog v-model="suiteDetailVisible" :title="$t('appAutomation.report.suiteReportDetail')" width="750px">
      <div v-if="selectedSuite">
        <el-descriptions :column="2" border>
          <el-descriptions-item :label="$t('appAutomation.report.suiteName')">{{ selectedSuite.name }}</el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.executionStatus')">
            <el-tag :type="getSuiteDisplayStatus(selectedSuite).type">
              {{ getSuiteDisplayStatus(selectedSuite).text }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.creator')">{{ selectedSuite.created_by_name || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.lastExecution')">{{ formatDateTime(selectedSuite.last_run_at) }}</el-descriptions-item>
        </el-descriptions>

        <!-- 用例级统计 -->
        <div class="detail-section">
          <h4>{{ $t('appAutomation.report.caseStatistics') }}</h4>
          <el-row :gutter="20">
            <el-col :span="8">
              <div class="detail-stat success-bg">
                <div class="detail-stat-num">{{ selectedSuite.passed_count || 0 }}</div>
                <div class="detail-stat-label">{{ $t('appAutomation.report.passedCases') }}</div>
              </div>
            </el-col>
            <el-col :span="8">
              <div class="detail-stat danger-bg">
                <div class="detail-stat-num">{{ selectedSuite.failed_count || 0 }}</div>
                <div class="detail-stat-label">{{ $t('appAutomation.report.failedCases') }}</div>
              </div>
            </el-col>
            <el-col :span="8">
              <div class="detail-stat info-bg">
                <div class="detail-stat-num">{{ selectedSuite.test_case_count || 0 }}</div>
                <div class="detail-stat-label">{{ $t('appAutomation.report.totalCases') }}</div>
              </div>
            </el-col>
          </el-row>
        </div>

        <div class="detail-section">
          <h4>{{ $t('appAutomation.report.casePassRate') }}</h4>
          <el-progress
            :percentage="getSuitePassRate(selectedSuite)"
            :color="getPassRateColor(getSuitePassRate(selectedSuite))"
            :stroke-width="20"
            :text-inside="true"
            style="margin-top:10px"
          />
        </div>
      </div>
      <template #footer>
        <el-button @click="suiteDetailVisible = false">{{ $t('appAutomation.common.close') }}</el-button>
        <el-button type="primary" @click="suiteDetailVisible = false; viewSuiteExecutions(selectedSuite)">{{ $t('appAutomation.report.viewExecutionRecords') }}</el-button>
      </template>
    </el-dialog>

    <!-- ==================== 套件执行记录弹窗 ==================== -->
    <el-dialog v-model="suiteExecVisible" :title="t('appAutomation.report.executionRecordsTitle', { name: selectedSuite?.name || '' })" width="900px">
      <el-alert v-if="suiteExecError" :title="$t('appAutomation.report.messages.loadExecRecordsFailed')" type="error" show-icon :closable="false" class="load-error">
        <template #default>
          <el-button type="primary" link :loading="suiteExecLoading" @click="retrySuiteExecutions">{{ $t('appAutomation.report.messages.retryLoad') }}</el-button>
        </template>
      </el-alert>
      <el-table :data="suiteExecRecords" v-loading="suiteExecLoading" border stripe max-height="500">
        <el-table-column :label="$t('appAutomation.report.testCase')" min-width="180">
          <template #default="{ row }">{{ row.case_name || '-' }}</template>
        </el-table-column>
        <el-table-column :label="$t('appAutomation.common.status')" width="90">
          <template #default="{ row }">
            <el-tag :type="getDisplayStatus(row.status, row.result).type" size="small">
              {{ getDisplayStatus(row.status, row.result).text }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('appAutomation.report.stepStatistics')" width="200">
          <template #default="{ row }">
            <div class="step-stats">
              <span style="color:#67c23a">{{ $t('appAutomation.status.passed') }} {{ row.passed_steps || 0 }}</span>
              <el-divider direction="vertical" />
              <span style="color:#f56c6c">{{ $t('appAutomation.status.failed') }} {{ row.failed_steps || 0 }}</span>
              <el-divider direction="vertical" />
              <span>{{ $t('appAutomation.report.total') }} {{ row.total_steps || 0 }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="$t('appAutomation.report.duration')" width="100">
          <template #default="{ row }">{{ formatDuration(row.duration) }}</template>
        </el-table-column>
        <el-table-column :label="$t('appAutomation.report.executionTime')" width="170">
          <template #default="{ row }">{{ formatDateTime(row.started_at) }}</template>
        </el-table-column>
        <el-table-column :label="$t('appAutomation.common.operation')" width="120" fixed="right">
          <template #default="{ row }">
            <el-button v-if="row.report_access_token" type="success" link size="small" @click="viewAllureReport(row)">{{ $t('appAutomation.report.allureReport') }}</el-button>
            <el-button v-if="row.error_message" type="danger" link size="small" @click="viewCaseDetail(row)">{{ $t('appAutomation.common.error') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <el-button @click="suiteExecVisible = false">{{ $t('appAutomation.common.close') }}</el-button>
      </template>
    </el-dialog>

    <!-- ==================== 用例详情弹窗 ==================== -->
    <el-dialog v-model="caseDetailVisible" :title="$t('appAutomation.report.caseExecutionReportDetail')" width="700px">
      <div v-if="selectedCase">
        <el-descriptions :column="2" border>
          <el-descriptions-item :label="$t('appAutomation.report.testCase')">{{ selectedCase.case_name || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.executionDevice')">{{ selectedCase.device_name || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.executionStatus')">
            <el-tag :type="getDisplayStatus(selectedCase.status, selectedCase.result).type">
              {{ getDisplayStatus(selectedCase.status, selectedCase.result).text }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.executor')">{{ selectedCase.user_name || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.startTime')">{{ formatDateTime(selectedCase.started_at) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.endTime')">{{ formatDateTime(selectedCase.finished_at) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.executionDuration')">{{ formatDuration(selectedCase.duration) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('appAutomation.report.stepPassRate')">
            <span :style="{ color: getPassRateColor(selectedCase.pass_rate), fontWeight: 'bold' }">
              {{ selectedCase.pass_rate || 0 }}%
            </span>
          </el-descriptions-item>
        </el-descriptions>

        <div class="detail-section">
          <h4>{{ $t('appAutomation.report.stepStatistics') }}</h4>
          <el-row :gutter="20">
            <el-col :span="8">
              <div class="detail-stat success-bg">
                <div class="detail-stat-num">{{ selectedCase.passed_steps || 0 }}</div>
                <div class="detail-stat-label">{{ $t('appAutomation.report.passedSteps') }}</div>
              </div>
            </el-col>
            <el-col :span="8">
              <div class="detail-stat danger-bg">
                <div class="detail-stat-num">{{ selectedCase.failed_steps || 0 }}</div>
                <div class="detail-stat-label">{{ $t('appAutomation.report.failedSteps') }}</div>
              </div>
            </el-col>
            <el-col :span="8">
              <div class="detail-stat info-bg">
                <div class="detail-stat-num">{{ selectedCase.total_steps || 0 }}</div>
                <div class="detail-stat-label">{{ $t('appAutomation.report.totalSteps') }}</div>
              </div>
            </el-col>
          </el-row>
        </div>

        <div v-if="selectedCase.error_message" class="detail-section">
          <h4>{{ $t('appAutomation.report.errorInfo') }}</h4>
          <el-alert :title="selectedCase.error_message" type="error" show-icon :closable="false" />
        </div>

        <div v-if="selectedCase.report_access_token" class="detail-section" style="text-align:center">
          <el-button type="primary" @click="viewAllureReport(selectedCase)">
            <el-icon><DataAnalysis /></el-icon>
            {{ $t('appAutomation.report.viewFullAllureReport') }}
          </el-button>
        </div>
      </div>
      <template #footer>
        <el-button @click="caseDetailVisible = false">{{ $t('appAutomation.common.close') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Search, DataAnalysis } from '@element-plus/icons-vue'
import {
  getExecutionList, getExecutionDetail, deleteExecution,
  getTestSuiteList, getTestSuiteExecutions,
  getAppProjects,
} from '@/api/app-automation.js'
import { getExecutionStatusType, getExecutionStatusText, getDisplayStatus, formatDateTime } from '@/utils/app-automation-helpers.js'
import { openAppExecutionReport } from '@/utils/app-automation-report.mjs'
import { fetchAllApiPages } from '@/utils/api-test-case-pagination.mjs'

const { t } = useI18n()

// ==================== 公共 ====================
const activeTab = ref('suite')
const projectList = ref([])
const projectLoading = ref(false)
const projectLoadError = ref(false)
let projectRequestVersion = 0
let disposed = false

async function loadProjects() {
  const requestVersion = ++projectRequestVersion
  const isCurrent = () => !disposed && requestVersion === projectRequestVersion
  projectLoading.value = true
  projectLoadError.value = false
  try {
    const projects = await fetchAllApiPages(
      (_url, { params }) => getAppProjects(params),
      '/app-automation/projects/',
      {},
      { pageSize: 100, isActive: isCurrent }
    )
    if (isCurrent()) projectList.value = projects
  } catch {
    if (isCurrent()) {
      projectList.value = []
      projectLoadError.value = true
      ElMessage.error(t('appAutomation.report.messages.loadProjectsFailed'))
    }
  } finally {
    if (isCurrent()) projectLoading.value = false
  }
}

function onTabChange(tab) {
  if (tab === 'suite' && suiteReports.value.length === 0) loadSuiteReports()
  if (tab === 'case' && caseReports.value.length === 0) loadCaseReports()
}

onMounted(() => {
  loadProjects()
  loadSuiteReports()
})

onBeforeUnmount(() => {
  disposed = true
  projectRequestVersion += 1
  suiteRequestVersion += 1
  caseRequestVersion += 1
  suiteExecRequestVersion += 1
})

// ==================== 套件报告 ====================
const suiteLoading = ref(false)
const suiteLoadError = ref(false)
let suiteRequestVersion = 0
const suiteReports = ref([])
const suiteSearch = ref('')
const suiteStatusFilter = ref('terminal')
const suiteProjectFilter = ref(null)
const suitePagination = reactive({ current: 1, size: 20, total: 0 })
const suiteDetailVisible = ref(false)
const suiteExecVisible = ref(false)
const suiteExecLoading = ref(false)
const suiteExecError = ref(false)
let suiteExecRequestVersion = 0
const suiteExecRecords = ref([])
const selectedSuite = ref(null)

const suiteStatsCards = computed(() => {
  const data = suiteReports.value
  const executed = data.filter(s => s.last_run_at)
  const success = executed.filter(s => s.execution_result === 'passed')
  const failed = executed.filter(s => s.execution_result === 'failed')
  const evaluated = executed.filter(s => !['unverified', 'skipped'].includes(s.execution_result))
  const avgRate = evaluated.length > 0
    ? Math.round(evaluated.reduce((sum, s) => sum + getSuitePassRate(s), 0) / evaluated.length)
    : 0
  return [
    { label: t('appAutomation.report.suiteTotal'), value: suitePagination.total, color: '#409eff' },
    { label: t('appAutomation.report.executed'), value: executed.length, color: '#67c23a' },
    { label: t('appAutomation.report.recentFailed'), value: failed.length, color: '#f56c6c' },
    { label: t('appAutomation.report.avgPassRate'), value: avgRate + '%', color: '#e6a23c' },
  ]
})

async function loadSuiteReports() {
  const requestVersion = ++suiteRequestVersion
  const isCurrent = () => !disposed && requestVersion === suiteRequestVersion
  const query = {
    page: suitePagination.current,
    page_size: suitePagination.size,
    project: suiteProjectFilter.value,
    search: suiteSearch.value,
    status: suiteStatusFilter.value,
  }
  suiteLoading.value = true
  suiteLoadError.value = false
  suiteReports.value = []
  try {
    const params = { page: query.page, page_size: query.page_size }
    if (query.project !== null && query.project !== undefined && query.project !== '') params.project = query.project
    if (query.search) params.search = query.search
    const outcome = query.status.startsWith('outcome:')
      ? query.status.slice('outcome:'.length)
      : ''
    if (outcome) {
      params.execution_result = outcome
    } else if (query.status === 'terminal' || !query.status) {
      params.execution_status__in = 'completed,error,success,failed'
    } else if (query.status !== 'all') {
      params.execution_status = query.status
    }
    const res = await getTestSuiteList(params)
    if (!isCurrent()) return
    const list = res.data.results || res.data || []
    suiteReports.value = list
    suitePagination.total = res.data.count ?? list.length
  } catch {
    if (isCurrent()) {
      suiteReports.value = []
      suitePagination.total = 0
      suiteLoadError.value = true
      ElMessage.error(t('appAutomation.report.messages.loadSuiteFailed'))
    }
  } finally {
    if (isCurrent()) suiteLoading.value = false
  }
}

function searchSuiteReports() {
  suitePagination.current = 1
  return loadSuiteReports()
}

function resetSuiteFilters() {
  suiteSearch.value = ''
  suiteStatusFilter.value = 'terminal'
  suiteProjectFilter.value = null
  suitePagination.current = 1
  return loadSuiteReports()
}

function viewSuiteDetail(suite) {
  selectedSuite.value = suite
  suiteDetailVisible.value = true
}

async function viewSuiteExecutions(suite) {
  const requestVersion = ++suiteExecRequestVersion
  const isCurrent = () => !disposed && requestVersion === suiteExecRequestVersion
  selectedSuite.value = suite
  suiteExecVisible.value = true
  suiteExecLoading.value = true
  suiteExecError.value = false
  suiteExecRecords.value = []
  try {
    const res = await getTestSuiteExecutions(suite.id)
    if (!isCurrent()) return
    suiteExecRecords.value = res.data.data || res.data.results || res.data || []
  } catch {
    if (isCurrent()) {
      suiteExecRecords.value = []
      suiteExecError.value = true
      ElMessage.error(t('appAutomation.report.messages.loadExecRecordsFailed'))
    }
  } finally {
    if (isCurrent()) suiteExecLoading.value = false
  }
}

function retrySuiteExecutions() {
  if (selectedSuite.value) return viewSuiteExecutions(selectedSuite.value)
}

function notifyReportFailure(result) {
  if (!result.opened) {
    const key = result.reason === 'blocked' ? 'reportPopupBlocked' : result.reason === 'failed' ? 'reportOpenFailed' : 'reportUnavailable'
    ElMessage.warning(t(`appAutomation.common.${key}`))
  }
}

async function viewSuiteAllureReport(suite) {
  const result = await openAppExecutionReport(async () => {
    const res = await getTestSuiteExecutions(suite.id)
    const records = res.data.data || res.data.results || res.data || []
    return records.find(record => record.report_access_token)?.id
  }, { fetchExecution: getExecutionDetail })
  notifyReportFailure(result)
}

async function deleteSuiteReport(suite) {
  try {
    await ElMessageBox.confirm(t('appAutomation.report.messages.deleteSuiteConfirm', { name: suite.name }), t('appAutomation.common.confirmDelete'), { type: 'warning' })
    const { deleteTestSuite } = await import('@/api/app-automation.js')
    await deleteTestSuite(suite.id)
    ElMessage.success(t('appAutomation.common.deleteSuccess'))
    loadSuiteReports()
  } catch (e) { if (e !== 'cancel') ElMessage.error(t('appAutomation.common.deleteFailed')) }
}

function getSuitePassRate(suite) {
  const total = suite.test_case_count || 0
  if (total === 0) return 0
  return Math.round(((suite.passed_count || 0) / total) * 100)
}

function getSuiteDisplayStatus(row) {
  const status = row.execution_status
  const result = row.execution_result
  if (status === 'not_run') return { type: 'info', text: t('appAutomation.status.notRun') }
  if (status === 'running') return { type: 'warning', text: t('appAutomation.status.running') }
  if (status === 'error') return { type: 'danger', text: t('appAutomation.report.executionError') }
  if (result === 'passed') return { type: 'success', text: t('appAutomation.status.passed') }
  if (result === 'failed') return { type: 'danger', text: t('appAutomation.status.failed') }
  if (result === 'skipped') return { type: 'warning', text: t('appAutomation.report.skipped') }
  if (result === 'unverified') return { type: 'warning', text: t('appAutomation.status.unverified') }
  // 向后兼容
  if (status === 'success') return { type: 'success', text: t('appAutomation.status.passed') }
  if (status === 'failed') return { type: 'danger', text: t('appAutomation.status.failed') }
  return { type: 'info', text: status }
}

// ==================== 用例报告 ====================
const caseLoading = ref(false)
const caseLoadError = ref(false)
let caseRequestVersion = 0
const caseReports = ref([])
const caseSearch = ref('')
const caseStatusFilter = ref('terminal')
const caseProjectFilter = ref(null)
const casePagination = reactive({ current: 1, size: 20, total: 0 })
const caseDetailVisible = ref(false)
const selectedCase = ref(null)

const caseStatsCards = computed(() => {
  const data = caseReports.value
  const success = data.filter(r => r.result === 'passed').length
  const failed = data.filter(r => r.result === 'failed').length
  const evaluated = data.filter(r => !['unverified', 'skipped'].includes(r.result))
  const avgRate = evaluated.length > 0
    ? Math.round(evaluated.reduce((sum, r) => sum + (r.pass_rate || 0), 0) / evaluated.length)
    : 0
  return [
    { label: t('appAutomation.report.totalReports'), value: casePagination.total, color: '#409eff' },
    { label: t('appAutomation.report.pagePassed'), value: success, color: '#67c23a' },
    { label: t('appAutomation.report.pageFailed'), value: failed, color: '#f56c6c' },
    { label: t('appAutomation.report.pageAvgPassRate'), value: avgRate + '%', color: '#e6a23c' },
  ]
})

async function loadCaseReports() {
  const requestVersion = ++caseRequestVersion
  const isCurrent = () => !disposed && requestVersion === caseRequestVersion
  const query = {
    page: casePagination.current,
    page_size: casePagination.size,
    project: caseProjectFilter.value,
    search: caseSearch.value,
    status: caseStatusFilter.value,
  }
  caseLoading.value = true
  caseLoadError.value = false
  caseReports.value = []
  try {
    const params = {
      page: query.page,
      page_size: query.page_size,
      ordering: '-created_at',
      'test_suite__isnull': true,  // 只查询单独执行的用例，排除套件执行记录
    }
    if (query.project !== null && query.project !== undefined && query.project !== '') params.project = query.project
    const outcome = query.status.startsWith('outcome:')
      ? query.status.slice('outcome:'.length)
      : ''
    if (outcome) {
      params.result = outcome
    } else if (query.status === 'terminal' || !query.status) {
      params.status__in = 'completed,error,stopped,success,failed'
    } else if (query.status !== 'all') {
      params.status = query.status
    }
    if (query.search) params.search = query.search

    const res = await getExecutionList(params)
    if (!isCurrent()) return
    const list = res.data.results || []
    caseReports.value = list
    casePagination.total = res.data.count ?? list.length
  } catch {
    if (isCurrent()) {
      caseReports.value = []
      casePagination.total = 0
      caseLoadError.value = true
      ElMessage.error(t('appAutomation.report.messages.loadCaseFailed'))
    }
  } finally {
    if (isCurrent()) caseLoading.value = false
  }
}

function searchCaseReports() {
  casePagination.current = 1
  return loadCaseReports()
}

function resetCaseFilters() {
  caseSearch.value = ''
  caseStatusFilter.value = 'terminal'
  caseProjectFilter.value = null
  casePagination.current = 1
  return loadCaseReports()
}

function viewCaseDetail(row) {
  selectedCase.value = row
  caseDetailVisible.value = true
}

async function viewAllureReport(row) {
  notifyReportFailure(await openAppExecutionReport(row?.id, { fetchExecution: getExecutionDetail }))
}

async function deleteCaseReport(row) {
  try {
    await ElMessageBox.confirm(t('appAutomation.report.messages.deleteCaseConfirm'), t('appAutomation.common.confirmDelete'), { type: 'warning' })
    await deleteExecution(row.id)
    ElMessage.success(t('appAutomation.common.deleteSuccess'))
    loadCaseReports()
  } catch (e) { if (e !== 'cancel') ElMessage.error(t('appAutomation.common.deleteFailed')) }
}

// getDisplayStatus 已从 helpers 导入

function getPassRateColor(rate) {
  if (rate >= 80) return '#67c23a'
  if (rate >= 50) return '#e6a23c'
  return '#f56c6c'
}

function formatDuration(seconds) {
  if (!seconds) return '-'
  if (seconds < 60) return t('appAutomation.report.durationSeconds', { n: Math.floor(seconds) })
  const min = Math.floor(seconds / 60)
  const sec = Math.floor(seconds % 60)
  return t('appAutomation.report.durationMinutesSeconds', { m: min, s: sec })
}
</script>

<style scoped>
.report-list { padding: 20px; }
.stats-row { display: flex; gap: 16px; margin-bottom: 20px; }
.stat-card { flex: 1; }
.stat-content { text-align: center; }
.stat-number { font-size: 28px; font-weight: bold; line-height: 1.6; }
.stat-label { font-size: 13px; color: #909399; }
.filters { margin-bottom: 20px; padding: 20px; background: #f8f9fa; border-radius: 8px; }
.load-error { margin: 0 0 16px; }
.pagination { margin-top: 20px; display: flex; justify-content: flex-end; }
.step-stats { display: flex; align-items: center; font-size: 13px; }
.detail-section { margin-top: 24px; }
.detail-section h4 { margin-bottom: 12px; color: #303133; }
.detail-stat { text-align: center; padding: 16px; border-radius: 8px; }
.detail-stat-num { font-size: 24px; font-weight: bold; }
.detail-stat-label { font-size: 13px; color: #606266; margin-top: 4px; }
.success-bg { background: #f0f9eb; color: #67c23a; }
.danger-bg { background: #fef0f0; color: #f56c6c; }
.info-bg { background: #f4f4f5; color: #909399; }
</style>
