# https://newpanjing.github.io/simpleui_docs/config.html#%E5%9B%BE%E6%A0%87%E8%AF%B4%E6%98%8E

from pathlib import Path
from decouple import config
from django.core.exceptions import ImproperlyConfigured
from django.core.management.utils import get_random_secret_key
import json
import os
import re

BASE_DIR = Path(__file__).resolve().parent.parent
if os.environ.pop('TESTHUB_APP_CONFIG_STDIN', None) == '1':
    import sys
    from .app_worker_config import read_worker_config
    config = read_worker_config(sys.stdin.buffer)

TESTING = os.environ.get('DJANGO_SETTINGS_MODULE') == 'backend.test_settings'
APP_ENV = config('APP_ENV', default='testing' if TESTING else 'production').strip().lower()


def parse_csv(value):
    return [item.strip() for item in value.split(',') if item.strip()]


DEBUG = config('DEBUG', default=TESTING, cast=bool)
# Optional deployment-owned, offline Chrome pair; never sourced from job data.
UI_CHROME_BINARY = config('UI_CHROME_BINARY', default='').strip()
UI_CHROMEDRIVER_PATH = config('UI_CHROMEDRIVER_PATH', default='').strip()
UI_SELENIUM_COMPATIBILITY = config(
    'UI_SELENIUM_COMPATIBILITY',
    default=APP_ENV in {'development', 'testing'},
    cast=bool,
)
_secret_key = config('SECRET_KEY', default='')
if _secret_key:
    SECRET_KEY = _secret_key
elif DEBUG and APP_ENV in {'development', 'testing'}:
    # Development/test processes get an ephemeral key instead of a shared default.
    SECRET_KEY = get_random_secret_key()
else:
    raise ImproperlyConfigured('SECRET_KEY must be set in production/staging')

_allowed_hosts_raw = config('ALLOWED_HOSTS', default='')
ALLOWED_HOSTS = parse_csv(_allowed_hosts_raw)
if not ALLOWED_HOSTS:
    if DEBUG and APP_ENV in {'development', 'testing'}:
        ALLOWED_HOSTS = ['localhost', '127.0.0.1', '[::1]']
    else:
        raise ImproperlyConfigured('ALLOWED_HOSTS must be set in production/staging')

DJANGO_APPS = [
    'simpleui',
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
]

THIRD_PARTY_APPS = [
    'rest_framework',
    'rest_framework.authtoken',
    'rest_framework_simplejwt',  # 添加JWT支持
    'rest_framework_simplejwt.token_blacklist',  # JWT token黑名单
    'corsheaders',
    'django_filters',
    'drf_spectacular',
    'channels',
]

ANALYTICS_ENABLED = config('ANALYTICS_ENABLED', default=False, cast=bool)
ANALYTICS_MAX_BATCH_SIZE = config('ANALYTICS_MAX_BATCH_SIZE', default=20, cast=int)
REGISTRATION_STATS_ENABLED = config('REGISTRATION_STATS_ENABLED', default=False, cast=bool)
REGISTRATION_STATS_VISIBLE_USERNAMES = config(
    'REGISTRATION_STATS_VISIBLE_USERNAMES',
    default='',
    cast=parse_csv,
)
APP_USE_HTTPS = config('APP_USE_HTTPS', default=not DEBUG, cast=bool)
APP_DEVICE_ALLOWED_CIDRS = parse_csv(config('APP_DEVICE_ALLOWED_CIDRS', default=''))
# Read through python-decouple so web and APP workers can share the service env or .env.
# Keep the JSON raw here; parse and validate it only when Appium is used.
APP_APPIUM_ENDPOINTS_JSON = config('APP_APPIUM_ENDPOINTS_JSON', default='')
_ocr_model_dir = config('APP_OCR_MODEL_DIR', default='').strip()
if _ocr_model_dir:
    _ocr_model_path = Path(_ocr_model_dir).expanduser()
    if not _ocr_model_path.is_absolute():
        _ocr_model_path = BASE_DIR / _ocr_model_path
    APP_OCR_MODEL_DIR = str(_ocr_model_path.resolve())
else:
    APP_OCR_MODEL_DIR = ''

# This server-owned map contains resolved values; clients may reference only its
# explicitly configured aliases and never choose environment variable names.
_SCENE_SECRET_ALIAS_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z')
_SCENE_PROJECT_ID_RE = re.compile(r'[1-9][0-9]{0,19}\Z')
try:
    _scene_secret_config = json.loads(config('APP_SCENE_SECRET_ALIASES_JSON', default='{}'))
except (TypeError, ValueError):
    raise ImproperlyConfigured('APP_SCENE_SECRET_ALIASES_JSON must use the project-scoped secret format') from None


def _valid_scene_secret_map(value):
    return (
        isinstance(value, dict)
        and len(value) <= 256
        and all(
            isinstance(alias, str)
            and _SCENE_SECRET_ALIAS_RE.fullmatch(alias)
            and isinstance(secret, str)
            and secret.strip()
            and len(secret) <= 16_384
            for alias, secret in value.items()
        )
    )


if (not isinstance(_scene_secret_config, dict)
        or set(_scene_secret_config) - {'projects', 'global'}):
    raise ImproperlyConfigured('APP_SCENE_SECRET_ALIASES_JSON must use the project-scoped secret format')
_scene_secret_projects = _scene_secret_config.get('projects', {})
_scene_secret_global = _scene_secret_config.get('global', {})
if (not isinstance(_scene_secret_projects, dict)
        or len(_scene_secret_projects) > 256
        or any(not isinstance(project_id, str)
               or not _SCENE_PROJECT_ID_RE.fullmatch(project_id)
               or not _valid_scene_secret_map(aliases)
               for project_id, aliases in _scene_secret_projects.items())
        or not _valid_scene_secret_map(_scene_secret_global)
        or sum(len(aliases) for aliases in _scene_secret_projects.values()) + len(_scene_secret_global) > 4096):
    raise ImproperlyConfigured('APP_SCENE_SECRET_ALIASES_JSON must use the project-scoped secret format')
APP_SCENE_SECRET_ALIASES = {
    'projects': _scene_secret_projects,
    'global': _scene_secret_global,
}
TRUST_PROXY_SSL_HEADER = config('TRUST_PROXY_SSL_HEADER', default=APP_USE_HTTPS, cast=bool)

QUALITY_INTELLIGENCE_ENABLED = config(
    'QUALITY_INTELLIGENCE_ENABLED', default=False, cast=bool
)
QUALITY_AI_ENABLED = config('QUALITY_AI_ENABLED', default=False, cast=bool)
EXECUTION_AI_SUGGESTIONS_ENABLED = config(
    'EXECUTION_AI_SUGGESTIONS_ENABLED', default=False, cast=bool
)

# MCP Server 总开关（协议端点 /api/mcp/，需 Daphne/ASGI 部署）
MCP_ENABLED = config('MCP_ENABLED', default=False, cast=bool)
# MCP 危险操作人工审批模式：默认要求控制台人工批准
MCP_HUMAN_APPROVAL = config('MCP_HUMAN_APPROVAL', default=True, cast=bool)
# MCP 协议端点 Host 白名单追加项（逗号分隔）：SDK 的 DNS Rebinding 防护
MCP_ALLOWED_HOSTS = config('MCP_ALLOWED_HOSTS', default='')

# Tests-as-Code sync credentials and destination policy.  Profile values are
# aliases from this server-owned map, never arbitrary environment variable names.
# Override with e.g. ``gitlab=TESTHUB_GITLAB_TOKEN,github=TESTHUB_GITHUB_TOKEN``.
TESTCASE_SYNC_SECRET_ALIASES = config(
    'TESTCASE_SYNC_SECRET_ALIASES',
    default='github=TESTHUB_GIT_TOKEN,gitlab=TESTHUB_GIT_TOKEN,TESTHUB_GIT_TOKEN=TESTHUB_GIT_TOKEN',
)
TESTCASE_SYNC_PROVIDER_HOSTS = {
    'github': parse_csv(config(
        'TESTCASE_SYNC_GITHUB_ALLOWED_HOSTS',
        default='github.com,api.github.com,raw.githubusercontent.com',
    )),
    'gitlab': parse_csv(config(
        'TESTCASE_SYNC_GITLAB_ALLOWED_HOSTS',
        default='gitlab.com',
    )),
}
TESTCASE_SYNC_ALLOWED_HOSTS = config('TESTCASE_SYNC_ALLOWED_HOSTS', default='')

# ---------- 监控中心（monitor）全局默认 ----------
# 自动监测持续 DOWN 时的重提醒周期、手动检测的冷却，均可在 .env 调整基线
MONITOR_DEFAULT_ALERT_REPEAT_INTERVAL = config(
    'MONITOR_DEFAULT_ALERT_REPEAT_INTERVAL', default=30, cast=int)
MONITOR_DEFAULT_MANUAL_ALERT_COOLDOWN = config(
    'MONITOR_DEFAULT_MANUAL_ALERT_COOLDOWN', default=5, cast=int)

LOCAL_APPS = [
    'apps.users',
    'apps.projects',
    'apps.testcases',
    'apps.testsuites',
    'apps.executions',
    'apps.reports',
    'apps.reviews',
    'apps.versions',
    'apps.defects',
    'apps.assistant',
    'apps.requirement_analysis',
    'apps.api_testing',
    'apps.ui_automation.apps.UiAutomationConfig',
    'apps.app_automation.apps.AppAutomationConfig',  # APP自动化测试
    'apps.core',
    'apps.data_factory',
    'apps.llm_judge',
    'apps.monitor',  # 监控中心
    'apps.perf_testing.apps.PerfTestingConfig',  # 性能测试
    'apps.mcp.apps.McpConfig',  # MCP Server（外部 Agent 驱动）
    'apps.quality_intelligence.apps.QualityIntelligenceConfig',
]

if ANALYTICS_ENABLED or REGISTRATION_STATS_ENABLED:
    LOCAL_APPS.append('apps.analytics')

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

MIDDLEWARE = [
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'backend.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'backend.wsgi.application'
ASGI_APPLICATION = 'backend.asgi.application'

_db_password = config('DB_PASSWORD', default='')
if APP_ENV not in {'development', 'testing'} and not _db_password:
    raise ImproperlyConfigured('DB_PASSWORD must be set in production/staging')

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.mysql',
        'NAME': config('DB_NAME', default='testhub'),
        'USER': config('DB_USER', default='root'),
        'PASSWORD': _db_password,  # 生产环境禁止空数据库密码
        'HOST': config('DB_HOST', default='127.0.0.1'),
        'PORT': config('DB_PORT', default='3306'),
        'CONN_MAX_AGE': config('DB_CONN_MAX_AGE', default=60, cast=int),
        'CONN_HEALTH_CHECKS': True,
        'OPTIONS': {
            'charset': 'utf8mb4',
            'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
        },
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

# Internationalization
# https://docs.djangoproject.com/en/4.2/topics/i18n/
# Supported language codes: 'en-us' (English), 'zh-hans' (Simplified Chinese), 'ja' (Japanese), 'ko' (Korean), etc.
# See: https://en.wikipedia.org/wiki/List_of_tz_database_time_zones for timezone list
LANGUAGE_CODE = config('LANGUAGE_CODE', default='zh-hans')
TIME_ZONE = config('TIME_ZONE', default='Asia/Shanghai')
USE_I18N = True
USE_TZ = True

STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'static_files')

# 数据工厂的静态文件目录
STATIC_FILES_URL = '/static_files/'
STATIC_FILES_ROOT = os.path.join(BASE_DIR, 'static_files')

MEDIA_URL = '/media/'
MEDIA_ROOT = os.path.join(BASE_DIR, 'media')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Custom User Model
AUTH_USER_MODEL = 'users.User'

# DRF Settings
REST_FRAMEWORK = {
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'apps.users.authentication.CITokenAuthentication',
        'rest_framework_simplejwt.authentication.JWTAuthentication',  # JWT认证（优先）
        'rest_framework.authentication.TokenAuthentication',  # 保留Token认证（兼容）
        'rest_framework.authentication.SessionAuthentication',
    ],
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
        'apps.users.permissions.CIServiceTokenPermission',
    ],
    'DEFAULT_PAGINATION_CLASS': 'rest_framework.pagination.PageNumberPagination',
    'PAGE_SIZE': 20,
    'DEFAULT_FILTER_BACKENDS': [
        'django_filters.rest_framework.DjangoFilterBackend',
        'rest_framework.filters.SearchFilter',
        'rest_framework.filters.OrderingFilter',
    ],
    'DEFAULT_SCHEMA_CLASS': 'drf_spectacular.openapi.AutoSchema',
    'DEFAULT_RENDERER_CLASSES': [
        'rest_framework.renderers.JSONRenderer',
    ],
}

# JWT Settings
from datetime import timedelta

SIMPLE_JWT = {
    'ACCESS_TOKEN_LIFETIME': timedelta(minutes=60),  # access_token 60分钟
    'REFRESH_TOKEN_LIFETIME': timedelta(days=7),  # refresh_token 7天
    'ROTATE_REFRESH_TOKENS': True,  # 刷新时轮换refresh_token
    'BLACKLIST_AFTER_ROTATION': True,  # 旧的refresh_token加入黑名单
    'UPDATE_LAST_LOGIN': True,  # 更新最后登录时间

    'ALGORITHM': 'HS256',
    'SIGNING_KEY': SECRET_KEY,
    'VERIFYING_KEY': None,
    'AUDIENCE': None,
    'ISSUER': None,
    'JWK_URL': None,
    'LEEWAY': 0,

    'AUTH_HEADER_TYPES': ('Bearer',),
    'AUTH_HEADER_NAME': 'HTTP_AUTHORIZATION',
    'USER_ID_FIELD': 'id',
    'USER_ID_CLAIM': 'user_id',
    'USER_AUTHENTICATION_RULE': 'rest_framework_simplejwt.authentication.default_user_authentication_rule',

    'AUTH_TOKEN_CLASSES': ('rest_framework_simplejwt.tokens.AccessToken',),
    'TOKEN_TYPE_CLAIM': 'token_type',
    'TOKEN_USER_CLASS': 'rest_framework_simplejwt.models.TokenUser',

    'JTI_CLAIM': 'jti',

    'SLIDING_TOKEN_REFRESH_EXP_CLAIM': 'refresh_exp',
    'SLIDING_TOKEN_LIFETIME': timedelta(minutes=5),
    'SLIDING_TOKEN_REFRESH_LIFETIME': timedelta(days=1),
}

# CSRF / Session Settings - 支持通过 .env 控制 HTTP/HTTPS
CSRF_USE_SESSIONS = config('CSRF_USE_SESSIONS', default=False, cast=bool)
CSRF_COOKIE_SECURE = config('CSRF_COOKIE_SECURE', default=APP_USE_HTTPS, cast=bool)
SESSION_COOKIE_SECURE = config('SESSION_COOKIE_SECURE', default=APP_USE_HTTPS, cast=bool)
CSRF_COOKIE_HTTPONLY = config('CSRF_COOKIE_HTTPONLY', default=not DEBUG, cast=bool)
CSRF_COOKIE_SAMESITE = config('CSRF_COOKIE_SAMESITE', default='Lax')
SESSION_COOKIE_SAMESITE = config('SESSION_COOKIE_SAMESITE', default='Lax')

if TRUST_PROXY_SSL_HEADER:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# CORS Settings
cors_origins_str = config('CORS_ALLOWED_ORIGINS', default='')
parsed_cors_origins = parse_csv(cors_origins_str)

if DEBUG:
    # 开发环境默认允许本地地址，同时合并环境变量里的配置
    # 优先使用环境变量配置的地址，确保服务器IP优先级最高
    CORS_ALLOWED_ORIGINS = [
        *parsed_cors_origins,  # 环境变量配置的地址优先
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
    ]
    CORS_ALLOW_CREDENTIALS = True
    # 支持EventSource (SSE) 的额外CORS头部
    CORS_ALLOW_HEADERS = [
        'accept',
        'accept-encoding',
        'authorization',
        'content-type',
        'dnt',
        'origin',
        'user-agent',
        'x-csrftoken',
        'x-requested-with',
        'cache-control',  # 添加 SSE 需要的头部
    ]
else:
    # 生产环境只允许显式配置的来源；同源部署无需 CORS_ALLOW_ALL_ORIGINS。
    CORS_ALLOWED_ORIGINS = parsed_cors_origins
    CORS_ALLOW_CREDENTIALS = True
    CORS_ALLOW_HEADERS = [
        'accept',
        'accept-encoding',
        'authorization',
        'content-type',
        'dnt',
        'origin',
        'user-agent',
        'x-csrftoken',
        'x-requested-with',
        'cache-control',  # 添加 SSE 需要的头部
    ]
    # SSE 需要的额外配置
    CORS_EXPOSE_HEADERS = ['Content-Type', 'Cache-Control']

# CSRF Settings
CSRF_TRUSTED_ORIGINS = config(
    'CSRF_TRUSTED_ORIGINS',
    default='http://localhost:3000,http://127.0.0.1:3000',
    cast=parse_csv,
)

# WebSocket handshakes require a ticket and an explicit trusted browser origin.
# Empty uses configured CORS origins plus concrete ALLOWED_HOSTS in ASGI.
WEBSOCKET_ALLOWED_ORIGINS = config('WEBSOCKET_ALLOWED_ORIGINS', default='', cast=parse_csv)

# Spectacular Settings
SPECTACULAR_SETTINGS = {
    'TITLE': 'TestHub API',
    'DESCRIPTION': 'Test Case Management Platform API',
    'VERSION': '1.0.0',
    'SERVE_INCLUDE_SCHEMA': False,
    # Preserve the published api_* operation IDs on both POSIX and Windows.
    # Auto-detection uses os.path.commonpath, whose separator depends on the OS.
    'SCHEMA_PATH_PREFIX': '/',
    'POSTPROCESSING_HOOKS': [
        'drf_spectacular.hooks.postprocess_schema_enums',
        'backend.openapi.preserve_enum_aliases',
        'backend.openapi.preserve_operation_ids',
    ],
    # Pin existing SDK component names, including names originally chosen by
    # the generator. Do not let an unrelated endpoint rename these types.
    'ENUM_NAME_OVERRIDES': {
        'StatusAfaEnum': 'apps.executions.models.ExecutionJob.STATUS_CHOICES',
        'Status7cfEnum': ['queued', 'running'],
        'Status9e4Enum': ['succeeded'],
        'Success597Enum': [(False, False)],
        'Success61dEnum': [(True, True)],
        'Engine383Enum': [('legacy', 'Legacy'), ('appium', 'Appium')],
        'ExecutionStatusA61Enum': 'apps.ui_automation.models.TestSuite.EXECUTION_STATUS_CHOICES',
        'ActionDe0Enum': ['click'],
        'Action372Enum': ['locate'],
        'DefaultOutputModeEnum': 'apps.requirement_analysis.models.GenerationConfig.OUTPUT_MODE_CHOICES',
        'OverallLabel5ffEnum': ['excellent', 'acceptable', 'needs_improvement', 'critical_failure'],
        'Direction310Enum': ['lower_better', 'higher_better'],
        'MetricEnum': ['avg_rt', 'p95_rt', 'p99_rt', 'tps'],
        # Keep the published QI schema component stable when adding CI results.
        'SourceTypeC42Enum': 'apps.quality_intelligence.models.QualitySourceType.choices',
        # Preserve the original quarantine action name when new audit streams add choices.
        'ActionEnum': 'apps.quality_intelligence.models.QualityQuarantineAudit.ACTION_CHOICES',
        'ExecutionFixtureActionEnum': 'apps.executions.models.ExecutionFixtureAudit.ACTION_CHOICES',
        'UiScriptRevisionActionEnum': 'apps.ui_automation.models.TestScriptRevision.ACTION_CHOICES',
        'ApiRequestTypeEnum': 'apps.api_testing.models.ApiRequest.REQUEST_TYPE_CHOICES',
        'AppExecutionResultEnum': 'apps.app_automation.models.AppTestSuite.EXECUTION_RESULT_CHOICES',
        'AppScheduledTaskTypeEnum': 'apps.app_automation.models.AppScheduledTask.TASK_TYPE_CHOICES',
        'AppScheduledTaskTriggerTypeEnum': 'apps.app_automation.models.AppScheduledTask.TRIGGER_TYPE_CHOICES',
        'AppScheduledTaskStatusEnum': 'apps.app_automation.models.AppScheduledTask.STATUS_CHOICES',
        'AppNotificationTypeEnum': 'apps.app_automation.models.AppScheduledTask.NOTIFICATION_TYPE_CHOICES',
        'ApiNotificationTypeEnum': 'apps.api_testing.models.TaskNotificationSetting.NOTIFICATION_TYPES',
        'ApiNotificationStatusEnum': 'apps.api_testing.models.NotificationLog.STATUS_CHOICES',
        'DataFactoryToolScenarioEnum': 'apps.data_factory.models.DataFactoryRecord.TOOL_SCENARIOS',
        'DefectSeverityEnum': 'apps.defects.models.Defect.SEVERITY_CHOICES',
        'DefectPriorityEnum': 'apps.defects.models.Defect.PRIORITY_CHOICES',
        'DefectStatusEnum': 'apps.defects.models.Defect.STATUS_CHOICES',
        'DefectSourceEnum': 'apps.defects.models.Defect.SOURCE_CHOICES',
        'ExecutionCaseStatusEnum': 'apps.executions.models.TestRunCase.STATUS_CHOICES',
        'ExecutionCasePriorityEnum': 'apps.executions.models.TestRunCase.PRIORITY_CHOICES',
        'EventTypeEnum': 'apps.executions.models.ExecutionEvent.EVENT_TYPES',
        'ExecutionNotificationEventTypeEnum': 'apps.executions.models.NOTIFICATION_EVENT_CHOICES',
        'ProviderEnum': 'apps.executions.models.ExecutionProfile.PROVIDER_CHOICES',
        'SourceType588Enum': 'apps.executions.models.EXECUTION_SOURCE_CHOICES',
        'PerfEngineEnum': 'apps.perf_testing.models.PerfScenario.ENGINE_CHOICES',
        'PerfExecutionStatusEnum': 'apps.perf_testing.models.PerfExecution.STATUS_CHOICES',
        'PerfExecutionTriggerTypeEnum': 'apps.perf_testing.models.PerfExecution.TRIGGER_TYPE_CHOICES',
        'PerfSlaResultEnum': 'apps.perf_testing.models.PerfExecution.SLA_RESULT_CHOICES',
        'ProjectStatusEnum': 'apps.projects.models.Project.STATUS_CHOICES',
        # Preserve published component names as additional responses describe
        # similarly named fields with different labels or wire values.
        'ProjectMemberRoleEnum': 'apps.projects.models.ProjectMember.ROLE_CHOICES',
        'GateZoneEnum': 'apps.llm_judge.models.JudgeRecord.ZONE_CHOICES',
        'OverallLabelEnum': 'apps.llm_judge.models.JudgeRecord.LABEL_CHOICES',
        'DirectionEnum': ['LOWER_IS_BETTER', 'HIGHER_IS_BETTER', 'EQUAL'],
        'TestCaseImportStatusEnum': 'apps.testcases.models.TestCaseImportRecord.STATUS_CHOICES',
        'TestCaseStatusEnum': 'apps.testcases.models.TestCase.STATUS_CHOICES',
        # UI and manual test cases both have a field named status but distinct choices.
        'UiTestCaseStatusEnum': 'apps.ui_automation.models.TestCase.STATUS_CHOICES',
        'RubricRuleSeverityEnum': 'apps.llm_judge.models.RubricRule.SEVERITY_CHOICES',
        'TaskExecutionLogStatusEnum': 'apps.api_testing.models.TaskExecutionLog.STATUS_CHOICES',
        'TestCaseReviewStatusEnum': 'apps.reviews.models.TestCaseReview.STATUS_CHOICES',
        'MonitorTargetStatusEnum': 'apps.monitor.models.TargetStatus.CHOICES',
        'UiElementTypeEnum': 'apps.ui_automation.models.Element.ELEMENT_TYPE_CHOICES',
        'UiEngineEnum': 'apps.ui_automation.models.TestCaseExecution.ENGINE_CHOICES',
        'UiProjectStatusEnum': 'apps.ui_automation.models.UiProject.STATUS_CHOICES',
        'UiTestCasePriorityEnum': 'apps.ui_automation.models.TestCase.PRIORITY_CHOICES',
        'ReviewPriorityEnum': 'apps.reviews.models.TestCaseReview.PRIORITY_CHOICES',
        'QualityTaxonomyCodeEnum': 'apps.quality_intelligence.models.QualityFailureCategory.choices',
    },
}

# Redis URL (used across celery, channels, and SMS verification)
_default_redis_url = 'redis://127.0.0.1:6379/0' if APP_ENV in {'development', 'testing'} else ''
REDIS_URL = config('REDIS_URL', default=_default_redis_url)
if APP_ENV not in {'development', 'testing'} and not REDIS_URL:
    raise ImproperlyConfigured('REDIS_URL must be set in production/staging')

# Celery Configuration
CELERY_BROKER_URL = REDIS_URL
CELERY_RESULT_BACKEND = REDIS_URL
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
CELERY_TASK_TRACK_STARTED = config('CELERY_TASK_TRACK_STARTED', default=True, cast=bool)
CELERY_WORKER_PREFETCH_MULTIPLIER = config('CELERY_WORKER_PREFETCH_MULTIPLIER', default=1, cast=int)
API_CASE_EXECUTION_STALE_AFTER_SECONDS = config(
    'API_CASE_EXECUTION_STALE_AFTER_SECONDS', default=300, cast=int,
)
# The documented Celery worker consumes the built-in ``celery`` queue.
REQUIREMENT_GENERATION_QUEUE = 'celery'
REQUIREMENT_GENERATION_WRITER_TIMEOUT_SECONDS = config(
    'REQUIREMENT_GENERATION_WRITER_TIMEOUT_SECONDS', default=900, cast=int,
)
REQUIREMENT_GENERATION_PROVIDER_RETRIES = config(
    'REQUIREMENT_GENERATION_PROVIDER_RETRIES', default=1, cast=int,
)
REQUIREMENT_GENERATION_STALE_AFTER_SECONDS = config(
    'REQUIREMENT_GENERATION_STALE_AFTER_SECONDS', default=8160, cast=int,
)
# The default queue continues serving installations with a single Celery worker.
# Set APP_EXECUTION_QUEUE=app_execution alongside the separate APP worker.
APP_EXECUTION_QUEUE = config('APP_EXECUTION_QUEUE', default='celery').strip() or 'celery'
CELERY_TASK_ROUTES = {
    'apps.requirement_analysis.tasks.generate_test_case_task': {'queue': REQUIREMENT_GENERATION_QUEUE},
    'apps.requirement_analysis.tasks.recover_stale_generation_tasks': {'queue': REQUIREMENT_GENERATION_QUEUE},
    'apps.app_automation.tasks.execute_app_test_task': {'queue': APP_EXECUTION_QUEUE},
    'apps.app_automation.tasks.execute_app_suite_task': {'queue': APP_EXECUTION_QUEUE},
    'apps.app_automation.tasks.execute_app_batch_task': {'queue': APP_EXECUTION_QUEUE},
    'apps.executions.source_workers.execute_app_source': {'queue': APP_EXECUTION_QUEUE},
    'apps.app_automation.appium_tasks.*': {'queue': 'app_interactive'},
}
# Durable unified-execution dispatch routes. Format: ``api=package.task,ui=package.task``.
# An empty default is fail-closed: the API reports unsupported until a
# source-specific worker task contract is explicitly deployed.
EXECUTION_DISPATCH_ROUTES = config('EXECUTION_DISPATCH_ROUTES', default='')
EXECUTION_SCALE_WARNING_JOBS = config('EXECUTION_SCALE_WARNING_JOBS', default=100000, cast=int)
EXECUTION_SCALE_WARNING_ARTIFACTS = config('EXECUTION_SCALE_WARNING_ARTIFACTS', default=100000, cast=int)
EXECUTION_SCALE_WARNING_ARTIFACT_BYTES = config('EXECUTION_SCALE_WARNING_ARTIFACT_BYTES', default=107374182400, cast=int)
QI_SCALE_WARNING_RUNS = config('QI_SCALE_WARNING_RUNS', default=100000, cast=int)
QI_SCALE_WARNING_EVIDENCE = config('QI_SCALE_WARNING_EVIDENCE', default=250000, cast=int)
# Durable unified-execution retry routes. Format: ``api=package.task,ui=package.task``.
# An empty default is fail-closed: the outbox consumer marks unsupported rows
# failed instead of claiming that a retry was dispatched.
EXECUTION_RETRY_DISPATCH_ROUTES = config('EXECUTION_RETRY_DISPATCH_ROUTES', default='')

# Channels Configuration
CHANNEL_LAYERS = {
    'default': {
        'BACKEND': 'channels_redis.core.RedisChannelLayer',
        'CONFIG': {
            'hosts': [REDIS_URL],
        },
    },
}

# SMS Configuration (阿里云短信)
SMS_ACCESS_KEY_ID = config('SMS_ACCESS_KEY_ID', default='')
SMS_ACCESS_KEY_SECRET = config('SMS_ACCESS_KEY_SECRET', default='')
SMS_SIGN_NAME = config('SMS_SIGN_NAME', default='杭州智穹云启科技')
SMS_REGISTER_TEMPLATE_CODE = config('SMS_REGISTER_TEMPLATE_CODE', default='SMS_133001115')

# Cache Configuration
CACHES = {
    'default': {
        'BACKEND': config(
            'CACHE_BACKEND',
            default='django.core.cache.backends.redis.RedisCache',
        ),
        'LOCATION': config('CACHE_URL', default=REDIS_URL),
        'TIMEOUT': 300,  # 默认缓存超时5分钟
    }
}

# Email Configuration
EMAIL_BACKEND = 'apps.api_testing.custom_email_backend.CustomEmailBackend'
EMAIL_HOST = config('EMAIL_HOST', default='smtp.gmail.com')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_USE_SSL = config('EMAIL_USE_SSL', default=False, cast=bool)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='webmaster@localhost')

# For 163 email with SSL, you might need this setting
EMAIL_TIMEOUT = 30

# Logging directories are created by SafeFileHandler when logging is configured.
log_dir = os.path.join(BASE_DIR, 'logs')

# Logging
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '{levelname} {asctime} {module} {process:d} {thread:d} {message}',
            'style': '{',
        },
        'simple': {
            'format': '{levelname} {message}',
            'style': '{',
        },
    },
    'handlers': {
        'file': {
            'level': 'INFO',
            'class': 'apps.core.logging_handlers.SafeFileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'app.log'),
            'formatter': 'verbose',
        },
        'error_file': {
            'level': 'ERROR',
            'class': 'apps.core.logging_handlers.SafeFileHandler',
            'filename': os.path.join(BASE_DIR, 'logs', 'error.log'),
            'formatter': 'verbose',
        },
        'console': {
            'level': 'DEBUG',
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
    },
    'loggers': {
        # 其他具体模块的 logger 配置
        'django': {
            'handlers': ['file', 'error_file', 'console'],
            'level': 'INFO',
            'propagate': True,
        },
        'apps.api_testing.views': {
            'handlers': ['file', 'error_file', 'console'],
            'level': 'INFO',
            'propagate': True,
        },
        'apps.data_factory.tools.json_tools': {
            'handlers': ['file', 'error_file', 'console'],
            'level': 'INFO',
            'propagate': False,
        },
        'apps.data_factory.tools.encoding_tools': {
            'handlers': ['file', 'error_file', 'console'],
            'level': 'INFO',
            'propagate': False,
        },
        'apps.data_factory.tools': {
            'handlers': ['file', 'error_file', 'console'],
            'level': 'INFO',
            'propagate': True,
        },
        'apps.analytics': {
            'handlers': ['file', 'error_file', 'console'],
            'level': 'INFO',
            'propagate': False,
        },
    },
    'root': {
        'handlers': ['file', 'error_file', 'console'],
        'level': 'INFO',
        # 'propagate': True,
    },
}

# 指定simpleui默认的主题,指定一个文件名，相对路径就从simpleui的theme目录读取
SIMPLEUI_DEFAULT_THEME = 'admin.lte.css'
# 是否显示图标
SIMPLEUI_DEFAULT_ICON = True
# 是否关闭登录页粒子效果
SIMPLEUI_LOGIN_PARTICLES = True
# 后台管理首页，可以是url或者html文件
# SIMPLEUI_HOME_PAGE = 'https://www.baidu.com/'  # 后面可以扩展为大屏显示做统计
# 自定义首页标题
# SIMPLEUI_HOME_TITLE = 'Dashboard'
# # 自定义首页图标 首页图标,支持element-ui和fontawesome的图标，参考https://fontawesome.com/icons图标
# SIMPLEUI_HOME_ICON = 'fa fa-gauge'
# 设置simpleui 点击首页图标跳转的地址
SIMPLEUI_INDEX = 'http://localhost:3000'
# 自定义后台的Logo
SIMPLEUI_LOGO = 'https://static.djangoproject.com/img/favicon.6dbf28c0650e.ico'
# 是否显示首页信息
SIMPLEUI_HOME_INFO = False
# 是否显示快捷入口
SIMPLEUI_HOME_QUICK = True
# 是否显示最近动作
SIMPLEUI_HOME_ACTION = True
# 使用分析
SIMPLEUI_ANALYSIS = False
# 离线模式
SIMPLEUI_STATIC_OFFLINE = True
# True或None 默认显示加载遮罩层，指定为False 不显示遮罩层。默认显示
SIMPLEUI_LOADING = True
# 设置菜单icon，参考https://element.eleme.cn/#/zh-CN/component/icon
SIMPLEUI_ICON = {
    # 一级菜单项
    '测试执行管理': 'el-icon-s-tools',
    '用户管理': 'el-icon-user-solid',
    '令牌黑名单': 'el-icon-warning-outline',
    '接口测试': 'el-icon-s-platform',
    '智能助手': 'el-icon-chat-dot-round',
    '用例评审管理': 'el-icon-edit-outline',
    '认证令牌': 'el-icon-key',
    '认证和授权': 'el-icon-s-check',
    '需求分析': 'el-icon-notebook-2',

    # 二级菜单项
    '测试执行': 'el-icon-s-operation',
    '测试执行历史': 'el-icon-time',
    '测试执行用例': 'el-icon-document',
    '测试计划': 'el-icon-document-checked',
    '用户': 'el-icon-user',
    '用户配置': 'el-icon-setting',
    'Blacklisted Tokens': 'el-icon-warning-outline',
    'Outstanding Tokens': 'el-icon-s-custom',
    'API请求': 'el-icon-s-promotion',
    'API集合': 'el-icon-s-grid',
    'API项目': 'el-icon-s-custom',
    '任务执行日志': 'el-icon-s-data',
    '定时任务': 'el-icon-time',
    '测试套件': 'el-icon-suitcase',
    '环境变量': 'el-icon-school',
    '请求历史': 'el-icon-odometer',
    '智能助手会话': 'el-icon-chat-dot-round',
    '智能助手消息': 'el-icon-message',
    '测试用例评审': 'el-icon-check',
    '评审分配': 'el-icon-guide',
    '评审意见': 'el-icon-s-custom',
    '评审模板': 'el-icon-document',
    'Tokens': 'el-icon-key',
    '组': 'el-icon-s-custom',
    '业务需求': 'el-icon-document-checked',
    '分析任务': 'el-icon-stopwatch',
    '生成的测试用例': 'el-icon-document',
    '需求文档': 'el-icon-document',
}

# 开发环境，暂时禁用迁移历史检查
# SILENCED_SYSTEM_CHECKS = ['django.db.migrations.InconsistentMigrationHistory']

# ==================== LLM 智能评分器配置 ====================
# 评分器 OpenAI 兼容配置（与平台既有 LLM 配置共用）
OPENAI_API_KEY = config('OPENAI_API_KEY', default='')
OPENAI_BASE_URL = config('OPENAI_BASE_URL', default=None)
# Judge 评分模型
JUDGE_MODEL = config('JUDGE_MODEL', default='deepseek-chat')
JUDGE_MOCK = config('JUDGE_MOCK', default=False, cast=bool)
JUDGE_N_RUNS = config('JUDGE_N_RUNS', default=3, cast=int)
JUDGE_CACHE_TIMEOUT = config('JUDGE_CACHE_TIMEOUT', default=3600, cast=int)
JUDGE_RULE_LLM_FALLBACK = config('JUDGE_RULE_LLM_FALLBACK', default=False, cast=bool)
# Rubric / KB 目录（放 MEDIA_ROOT 下）
JUDGE_RUBRIC_DIR = os.path.join(MEDIA_ROOT, 'judge_rubrics')
JUDGE_KB_DIR = os.path.join(MEDIA_ROOT, 'judge_kb')

# ==================== 性能测试模块配置 ====================
# 容量护栏：超过阈值时预检拦截，避免压力机自身成为瓶颈导致数据失真
PERF_MAX_CONCURRENCY = config('PERF_MAX_CONCURRENCY', default=1000, cast=int)
PERF_MAX_TARGET_RPS = config('PERF_MAX_TARGET_RPS', default=5000, cast=int)
PERF_MAX_DURATION = config('PERF_MAX_DURATION', default=7200, cast=int)  # 单次压测最长 2 小时
PERF_MAX_CONCURRENT_EXECUTIONS = config('PERF_MAX_CONCURRENT_EXECUTIONS', default=2, cast=int)

# 生产环境黑名单：base_url 命中则预检直接拦截，逗号分隔（支持后缀匹配）
PERF_FORBIDDEN_HOSTS = [
    h.strip() for h in config('PERF_FORBIDDEN_HOSTS', default='').split(',') if h.strip()
]
# Internal/loopback targets are denied by default. Test environments may opt in explicitly.
PERF_ALLOW_PRIVATE_TARGETS = config('PERF_ALLOW_PRIVATE_TARGETS', default=False, cast=bool)
UI_ALLOW_PRIVATE_TARGETS = config(
    'UI_ALLOW_PRIVATE_TARGETS', default=False, cast=bool,
)
UI_ALLOWED_PRIVATE_CIDRS = config('UI_ALLOWED_PRIVATE_CIDRS', default='', cast=parse_csv)
MONITOR_ALLOW_PRIVATE_TARGETS = config('MONITOR_ALLOW_PRIVATE_TARGETS', default=False, cast=bool)

# 数据保留策略
PERF_RETENTION_DAYS = config('PERF_RETENTION_DAYS', default=90, cast=int)        # 执行记录
PERF_ARTIFACT_RETENTION_DAYS = config('PERF_ARTIFACT_RETENTION_DAYS', default=30, cast=int)  # 产物文件

# 压力机自监控告警阈值
PERF_LOAD_GEN_CPU_WARN = config('PERF_LOAD_GEN_CPU_WARN', default=85.0, cast=float)
