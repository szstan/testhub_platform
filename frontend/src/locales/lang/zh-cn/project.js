export default {
  project: {
    // List page
    projectManagement: '项目管理',
    newProject: '新建项目',
    searchPlaceholder: '搜索项目名称',
    statusFilter: '状态筛选',
    projectName: '项目名称',
    description: '描述',
    status: '状态',
    owner: '负责人',
    createdAt: '创建时间',
    actions: '操作',

    // Status
    active: '进行中',
    paused: '已暂停',
    completed: '已完成',
    archived: '已归档',

    // Dialog
    editProject: '编辑项目',
    createProject: '新建项目',
    projectNamePlaceholder: '请输入项目名称',
    projectDescription: '项目描述',
    projectDescriptionPlaceholder: '请输入项目描述',
    selectStatus: '请选择状态',
    update: '更新',
    create: '创建',

    // Validation
    projectNameRequired: '请输入项目名称',
    projectNameLength: '项目名称长度在 2 到 200 个字符',
    projectStatusRequired: '请选择项目状态',

    // Messages
    fetchListFailed: '获取项目列表失败',
    updateSuccess: '项目更新成功',
    createSuccess: '项目创建成功',
    updateFailed: '项目更新失败',
    createFailed: '项目创建失败',
    deleteConfirm: '确定要删除这个项目吗？',
    deleteSuccess: '项目删除成功',
    deleteFailed: '项目删除失败',

    // Detail page
    projectDetail: '项目详情',
    projectInfo: '项目信息',
    noDescription: '暂无描述',
    projectMembers: '项目成员',
    addMember: '添加成员',
    username: '用户名',
    email: '邮箱',
    role: '角色',
    joinedAt: '加入时间',
    removeMember: '删除',
    environments: '环境配置',
    addEnvironment: '添加环境',
    environmentName: '环境名称',
    baseUrl: '基础URL',
    defaultEnvironment: '默认环境',
    yes: '是',
    no: '否',
    fetchDetailFailed: '获取项目详情失败',
    memberDeleteSuccess: '成员删除成功',
    memberDeleteFailed: '删除成员失败',
    memberDeleteConfirm: '确定移除此项目成员吗？',
    memberAddSuccess: '成员添加成功',
    memberAddFailed: '添加成员失败',
    memberUsernamePlaceholder: '输入现有账号的准确用户名',
    memberUsernameRequired: '请输入用户名',
    memberRoleRequired: '请选择成员角色',
    roles: { owner: '负责人', admin: '管理员', developer: '开发者', tester: '测试者', viewer: '观察者' },
    environmentNameRequired: '请输入环境名称',
    environmentUrlRequired: '请输入基础 URL',
    environmentUrlInvalid: '请输入完整有效的 URL',
    environmentAddSuccess: '环境添加成功',
    environmentAddFailed: '添加环境失败',
    readOnly: '只读',
    retry: '重试'
  },
  home: {
    inbox: {
      title: '我的工作台', plans: '指派给我的活动计划', reviews: '待我评审', assigned: '待我处理的缺陷', verify: '我提交的待回归缺陷',
      failed: '可见项目近 7 天失败或阻塞', severe: '管理范围内严重缺陷', unassigned: '未分派的新建或重开缺陷', queued: '排队任务',
      error: '工作台加载失败，点击重试', refresh: '刷新', decisions: '发布证据核对', maintenance: '自动化维护', devices: '设备管理',
    },
    // Header
    user: '用户',
    logout: '退出登录',
    logoutConfirm: '确定要退出登录吗？',
    logoutSuccess: '已退出登录',

    // Language
    language: {
      current: '中文',
      zhCN: '简体中文',
      en: 'English'
    },

    // Title
    title: 'TestHub 测试平台',
    subtitle: '一站式智能化测试解决方案',

    // Cards
    aiCaseGeneration: 'AI用例生成',
    aiCaseGenerationDesc: '智能分析需求，自动生成测试用例',
    apiTesting: '接口测试',
    apiTestingDesc: '高效的接口自动化测试与管理',
    uiAutomation: 'UI自动化测试',
    uiAutomationDesc: '可视化的Web/App UI自动化测试',
    defectManagement: 'Bug缺陷管理',
    defectManagementDesc: '缺陷提交、指派、回归验证、关闭和报表分析',
    dataFactory: '数据工厂',
    dataFactoryDesc: '灵活的测试数据构造与管理',
    appAutomation: 'APP自动化测试',
    appAutomationDesc: '基于Airtest的Android APP自动化测试',
    aiIntelligentMode: 'AI 智能模式',
    aiIntelligentModeDesc: '基于自然语言的智能化测试执行',
    aiEvaluator: 'AI评测师',
    aiEvaluatorDesc: '基于评测师知识库，提供专业软件测试问答',
    configCenter: '配置中心',
    configCenterDesc: '系统环境、AI模型及通知配置',
    monitorCenter: '监控中心',
    monitorCenterDesc: '接口可用性监控与多通道实时告警',
    performanceTesting: '性能测试',
    performanceTestingDesc: '复用接口资产的一键压测、实时监控与性能基线',
    mcpConsole: 'MCP 控制台',
    mcpConsoleDesc: 'MCP 工具调用日志与危险操作待确认审批',
    docsCenter: '文档中心',
    docsCenterDesc: '平台使用手册与功能说明文档在线浏览',

    // Messages
    featureInDevelopment: '功能正在开发中......',
    mobileTipTitle: '请使用电脑端访问',
    mobileTipDesc: '本平台需在电脑浏览器中使用，请复制链接或切换至电脑打开 TestHub。',
    mobileTipOk: '我知道了',
    "qualityIntelligenceDesc": "汇总质量信号、执行结果和失败分析"
  },
  profile: {
    // Page
    title: '个人设置',
    basicInfo: '基本信息',
    changePassword: '修改密码',

    // Basic Info
    username: '用户名',
    email: '邮箱',
    name: '姓名',
    department: '部门',
    position: '职位',

    // Password
    currentPassword: '当前密码',
    newPassword: '新密码',
    confirmPassword: '确认密码',
    changePasswordButton: '修改密码',
    invalidEmail: '请输入有效邮箱',
    passwordRequired: '请输入当前密码',
    passwordLength: '新密码长度需为 8 到 128 个字符',
    passwordMismatch: '两次新密码不一致',
    saveSuccess: '个人资料已保存',
    saveFailed: '个人资料保存失败',
    passwordChanged: '密码已更新，请重新登录',
    passwordChangeFailed: '密码修改失败'
  }
}
