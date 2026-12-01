import elementEn from 'element-plus/es/locale/lang/en'
import common from './common.js'
import navModule from './nav.js'
import auth from './auth.js'
import projectModule from './project.js'
import testcaseModule from './testcase.js'
import execution from './execution.js'
import report from './report.js'
import reviewModule from './review.js'
import version from './version.js'
import requirementModule from './requirement.js'
import apiTestingModule from './api-testing.js'
import uiAutomationModule from './ui-automation.js'
import workbenchDashboard from './ui-workbench-dashboard.js'
import workbenchExecution from './ui-workbench-execution.js'
import workbenchOnboarding from './ui-workbench-onboarding.js'
import workbenchResults from './ui-workbench-results.js'
import appAutomationModule from './app-automation.js'
import configurationModule from './configuration.js'
import assistantModule from './assistant.js'
import dataFactoryModule from './data-factory.js'
import notificationModule from './notification.js'
import defectsModule from './defects.js'
import llmJudgeModule from './llm-judge.js'
import monitorModule from './monitor.js'
import performanceTestingModule from './performance-testing.js'
import mcpModule from './mcp.js'
import docsModule from './docs.js'
import qualityIntelligence from './quality-intelligence.js'

export default {
  // 模块化导出
  common,
  auth,
  execution,
  report,
  version,

  // 导航模块
  nav: navModule.nav,
  modules: navModule.modules,
  menu: navModule.menu,

  // 项目模块
  project: projectModule.project,
  home: projectModule.home,
  profile: projectModule.profile,

  // 测试用例模块
  testcase: testcaseModule.testcase,
  testSuite: testcaseModule.testSuite,

  // Review Module
  reviewList: reviewModule.reviewList,
  reviewForm: reviewModule.reviewForm,
  reviewDetail: reviewModule.reviewDetail,
  reviewTemplate: reviewModule.reviewTemplate,

  // 需求分析模块
  requirementAnalysis: requirementModule.requirementAnalysis,
  generatedTestCases: requirementModule.generatedTestCases,
  promptConfig: requirementModule.promptConfig,
  generationConfig: requirementModule.generationConfig,
  taskDetail: requirementModule.taskDetail,
  configGuide: requirementModule.configGuide,

  // API Testing Module
  apiTesting: apiTestingModule,

  // UI Automation Module
  uiAutomation: { ...uiAutomationModule, workbenchDashboard, workbenchExecution, workbenchOnboarding, workbenchResults },

  // APP Automation Module
  appAutomation: appAutomationModule,

  // Configuration Center Module
  configuration: configurationModule,

  // AI Assistant Module
  assistant: assistantModule,

  // Data Factory Module
  dataFactory: dataFactoryModule,

  // Notification Module
  notification: notificationModule,
  defects: defectsModule,

  // LLM Judge Module
  llmJudge: llmJudgeModule,

  // Monitor Module
  monitor: monitorModule,

  // Performance Testing Module
  performanceTesting: performanceTestingModule,

  // MCP Module
  mcp: mcpModule,

  // Docs Center
  docs: docsModule.docs,

  // Quality Intelligence module
  qualityIntelligence,

  // Element Plus 语言包
  ...elementEn
}
