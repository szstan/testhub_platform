export default {
  project: {
    // List page
    projectManagement: 'Project Management',
    newProject: 'New Project',
    searchPlaceholder: 'Search project name',
    statusFilter: 'Status Filter',
    projectName: 'Project Name',
    description: 'Description',
    status: 'Status',
    owner: 'Owner',
    createdAt: 'Created At',
    actions: 'Actions',

    // Status
    active: 'Active',
    paused: 'Paused',
    completed: 'Completed',
    archived: 'Archived',

    // Dialog
    editProject: 'Edit Project',
    createProject: 'New Project',
    projectNamePlaceholder: 'Enter project name',
    projectDescription: 'Project Description',
    projectDescriptionPlaceholder: 'Enter project description',
    selectStatus: 'Select status',
    update: 'Update',
    create: 'Create',

    // Validation
    projectNameRequired: 'Please enter project name',
    projectNameLength: 'Project name length must be between 2 and 200 characters',
    projectStatusRequired: 'Please select project status',

    // Messages
    fetchListFailed: 'Failed to fetch project list',
    updateSuccess: 'Project updated successfully',
    createSuccess: 'Project created successfully',
    updateFailed: 'Failed to update project',
    createFailed: 'Failed to create project',
    deleteConfirm: 'Are you sure to delete this project?',
    deleteSuccess: 'Project deleted successfully',
    deleteFailed: 'Failed to delete project',

    // Detail page
    projectDetail: 'Project Details',
    projectInfo: 'Project Info',
    noDescription: 'No description',
    projectMembers: 'Project Members',
    addMember: 'Add Member',
    username: 'Username',
    email: 'Email',
    role: 'Role',
    joinedAt: 'Joined At',
    removeMember: 'Remove',
    environments: 'Environments',
    addEnvironment: 'Add Environment',
    environmentName: 'Environment Name',
    baseUrl: 'Base URL',
    defaultEnvironment: 'Default Environment',
    yes: 'Yes',
    no: 'No',
    fetchDetailFailed: 'Failed to fetch project details',
    memberDeleteSuccess: 'Member deleted successfully',
    memberDeleteFailed: 'Failed to delete member',
    memberDeleteConfirm: 'Remove this project member?',
    memberAddSuccess: 'Member added',
    memberAddFailed: 'Failed to add member',
    memberUsernamePlaceholder: 'Enter the exact username of an existing account',
    memberUsernameRequired: 'Enter a username',
    memberRoleRequired: 'Select a member role',
    roles: { owner: 'Owner', admin: 'Administrator', developer: 'Developer', tester: 'Tester', viewer: 'Viewer' },
    environmentNameRequired: 'Enter an environment name',
    environmentUrlRequired: 'Enter a base URL',
    environmentUrlInvalid: 'Enter a complete valid URL',
    environmentAddSuccess: 'Environment added',
    environmentAddFailed: 'Failed to add environment',
    readOnly: 'Read only',
    retry: 'Retry'
  },
  home: {
    inbox: {
      title: 'My workspace', plans: 'Active plans assigned to me', reviews: 'Awaiting my review', assigned: 'My open assignments', verify: 'My defects awaiting verification',
      failed: 'Failed or blocked in visible projects (7d)', severe: 'Severe defects in managed projects', unassigned: 'New or reopened without an owner', queued: 'Queued jobs',
      error: 'Cannot load workspace. Retry', refresh: 'Refresh', decisions: 'Release evidence', maintenance: 'Automation maintenance', devices: 'Devices',
    },
    // Header
    user: 'User',
    logout: 'Logout',
    logoutConfirm: 'Are you sure to logout?',
    logoutSuccess: 'Logged out successfully',

    // Language
    language: {
      current: 'English',
      zhCN: '简体中文',
      en: 'English'
    },

    // Title
    title: 'TestHub Testing Platform',
    subtitle: 'All-in-One Intelligent Testing Solution',

    // Cards
    aiCaseGeneration: 'AI Case Generation',
    aiCaseGenerationDesc: 'Intelligently analyze requirements, auto-generate test cases',
    apiTesting: 'API Testing',
    apiTestingDesc: 'Efficient API automation testing and management',
    uiAutomation: 'UI Automation Testing',
    uiAutomationDesc: 'Visual Web/App UI automation testing',
    defectManagement: 'Bug Management',
    defectManagementDesc: 'Defect submission, assignment, regression verification, closure and reporting',
    dataFactory: 'Data Factory',
    dataFactoryDesc: 'Flexible test data construction and management',
    appAutomation: 'APP Automation',
    appAutomationDesc: 'Android APP automation based on Airtest',
    aiIntelligentMode: 'AI Intelligent Mode',
    aiIntelligentModeDesc: 'Natural language-based intelligent test execution',
    aiEvaluator: 'AI Evaluator',
    aiEvaluatorDesc: 'Professional software testing Q&A based on evaluator knowledge base',
    configCenter: 'Configuration Center',
    configCenterDesc: 'System environment, AI model and notification configuration',
    monitorCenter: 'Monitor Center',
    monitorCenterDesc: 'API availability monitoring with multi-channel realtime alerts',
    performanceTesting: 'Performance Testing',
    performanceTestingDesc: 'Reuse API assets for one-click load testing, realtime monitoring and performance baselines',
    mcpConsole: 'MCP Console',
    mcpConsoleDesc: 'MCP tool call logs and dangerous action approval',
    docsCenter: 'Docs Center',
    docsCenterDesc: 'Browse platform manuals and feature documentation online',

    // Messages
    featureInDevelopment: 'Feature is under development......',
    mobileTipTitle: 'Please use on desktop',
    mobileTipDesc: 'TestHub must be used in a desktop browser. Please switch to a computer to continue.',
    mobileTipOk: 'Got it',
    "qualityIntelligenceDesc": "Explore quality signals, execution results and failure analysis"
  },
  profile: {
    // Page
    title: 'Profile Settings',
    basicInfo: 'Basic Information',
    changePassword: 'Change Password',

    // Basic Info
    username: 'Username',
    email: 'Email',
    name: 'Name',
    department: 'Department',
    position: 'Position',

    // Password
    currentPassword: 'Current Password',
    newPassword: 'New Password',
    confirmPassword: 'Confirm Password',
    changePasswordButton: 'Change Password',
    invalidEmail: 'Enter a valid email address',
    passwordRequired: 'Enter your current password',
    passwordLength: 'Use 8 to 128 characters for the new password',
    passwordMismatch: 'The new passwords do not match',
    saveSuccess: 'Profile saved',
    saveFailed: 'Failed to save profile',
    passwordChanged: 'Password updated. Please sign in again.',
    passwordChangeFailed: 'Failed to change password'
  }
}
