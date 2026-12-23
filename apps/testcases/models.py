import hashlib
import uuid

from django.db import models
from django.utils import timezone
from apps.users.models import User
from apps.projects.models import Project
from apps.versions.models import Version

def _new_external_ref():
    return f'TC-{uuid.uuid4().hex[:12].upper()}'


class TestCase(models.Model):
    """测试用例模型"""
    __test__ = False
    PRIORITY_CHOICES = [
        ('low', '低'),
        ('medium', '中'),
        ('high', '高'),
        ('critical', '紧急'),
    ]
    
    STATUS_CHOICES = [
        ('draft', '草稿'),
        ('active', '激活'),
        ('deprecated', '废弃'),
    ]
    
    TYPE_CHOICES = [
        ('functional', '功能测试'),
        ('integration', '集成测试'),
        ('api', 'API测试'),
        ('ui', 'UI测试'),
        ('performance', '性能测试'),
        ('security', '安全测试'),
    ]
    
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='testcases')
    external_ref = models.CharField(max_length=255, default=_new_external_ref, verbose_name='外部引用标识')
    versions = models.ManyToManyField(Version, blank=True, related_name='testcases', verbose_name='关联版本')
    title = models.CharField(max_length=500, verbose_name='用例标题')
    description = models.TextField(blank=True, verbose_name='用例描述')
    preconditions = models.TextField(blank=True, verbose_name='前置条件')
    steps = models.TextField(blank=True, max_length=1000, verbose_name='操作步骤')
    expected_result = models.TextField(verbose_name='预期结果')
    priority = models.CharField(max_length=20, choices=PRIORITY_CHOICES, default='medium', verbose_name='优先级')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft', verbose_name='状态')
    test_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default='functional', verbose_name='测试类型')
    tags = models.JSONField(default=list, verbose_name='标签')
    author = models.ForeignKey(User, on_delete=models.CASCADE, related_name='authored_testcases', verbose_name='作者')
    assignee = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_testcases', verbose_name='指派人')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='创建时间')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='更新时间')
    
    def __str__(self):
        return self.title
    
    class Meta:
        db_table = 'testcases'
        verbose_name = '测试用例'
        verbose_name_plural = '测试用例'
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['project', 'external_ref'],
                name='testcase_project_external_ref_uniq',
            ),
        ]

class TestCaseStep(models.Model):
    """测试用例步骤"""
    __test__ = False
    testcase = models.ForeignKey(TestCase, on_delete=models.CASCADE, related_name='step_details')
    step_number = models.PositiveIntegerField(verbose_name='步骤序号')
    action = models.TextField(verbose_name='操作')
    expected = models.TextField(verbose_name='预期结果')
    
    class Meta:
        db_table = 'testcase_steps'
        unique_together = ['testcase', 'step_number']
        ordering = ['step_number']
        verbose_name = '测试用例步骤'
        verbose_name_plural = '测试用例步骤'

class TestCaseAttachment(models.Model):
    """测试用例附件"""
    __test__ = False
    testcase = models.ForeignKey(TestCase, on_delete=models.CASCADE, related_name='attachments')
    name = models.CharField(max_length=255, verbose_name='附件名称')
    file = models.FileField(upload_to='testcase_attachments/', verbose_name='文件')
    uploaded_by = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name='上传者')
    uploaded_at = models.DateTimeField(default=timezone.now, verbose_name='上传时间')
    
    class Meta:
        db_table = 'testcase_attachments'
        verbose_name = '测试用例附件'
        verbose_name_plural = '测试用例附件'

class TestCaseComment(models.Model):
    """测试用例评论"""
    __test__ = False
    testcase = models.ForeignKey(TestCase, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(User, on_delete=models.CASCADE, verbose_name='评论者')
    content = models.TextField(verbose_name='评论内容')
    created_at = models.DateTimeField(default=timezone.now, verbose_name='评论时间')

    class Meta:
        db_table = 'testcase_comments'
        verbose_name = '测试用例评论'
        verbose_name_plural = '测试用例评论'
        ordering = ['-created_at']


class TestCaseImportRecord(models.Model):
    """测试用例 Excel 导入记录"""
    __test__ = False

    STATUS_CHOICES = [
        ('pending', '等待中'),
        ('importing', '导入中'),
        ('completed', '已完成'),
        ('partial_success', '部分成功'),
        ('failed', '失败'),
    ]

    import_no = models.CharField(max_length=50, unique=True, verbose_name='导入编号')
    project = models.ForeignKey(
        Project,
        on_delete=models.CASCADE,
        related_name='testcase_import_records',
        verbose_name='关联项目'
    )
    import_file = models.FileField(upload_to='testcase_imports/', verbose_name='导入文件')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', verbose_name='状态')
    progress = models.IntegerField(default=0, verbose_name='进度')
    total_rows = models.IntegerField(default=0, verbose_name='总行数')
    success_count = models.IntegerField(default=0, verbose_name='成功数')
    failed_count = models.IntegerField(default=0, verbose_name='失败数')
    skip_count = models.IntegerField(default=0, verbose_name='跳过数')
    error_message = models.TextField(blank=True, verbose_name='错误信息')
    failure_details = models.JSONField(default=list, blank=True, verbose_name='失败明细')
    failure_report_file = models.FileField(
        upload_to='testcase_import_failures/',
        blank=True,
        null=True,
        verbose_name='失败明细文件'
    )
    template_version = models.CharField(max_length=20, default='v1', verbose_name='模板版本')
    celery_task_id = models.CharField(max_length=100, blank=True, verbose_name='Celery任务ID')
    created_by = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='testcase_import_records',
        verbose_name='创建者'
    )
    created_at = models.DateTimeField(default=timezone.now, verbose_name='创建时间')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='更新时间')
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name='完成时间')

    class Meta:
        db_table = 'testcase_import_records'
        verbose_name = '测试用例导入记录'
        verbose_name_plural = '测试用例导入记录'
        ordering = ['-created_at']

class TestCaseSyncProfile(models.Model):
    """Project-scoped GitHub/GitLab Tests as Code synchronization profile."""
    __test__ = False

    PROVIDER_CHOICES = (
        ('github', 'GitHub'),
        ('gitlab', 'GitLab'),
    )

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='testcase_sync_profiles')
    name = models.CharField(max_length=160)
    provider = models.CharField(max_length=16, choices=PROVIDER_CHOICES)
    repository_url = models.URLField(max_length=512)
    api_base_url = models.URLField(max_length=512, blank=True, default='')
    branch = models.CharField(max_length=255, default='main')
    path = models.CharField(max_length=512, blank=True, default='')
    token_env_ref = models.CharField(max_length=255, blank=True, default='')
    enabled = models.BooleanField(default=True)
    last_commit_sha = models.CharField(max_length=128, blank=True, default='')
    last_sync_at = models.DateTimeField(null=True, blank=True)
    sync_status = models.CharField(
        max_length=16,
        choices=(
            ('idle', 'Idle'),
            ('queued', 'Queued'),
            ('running', 'Running'),
            ('completed', 'Completed'),
            ('failed', 'Failed'),
        ),
        default='idle',
    )
    sync_task_id = models.CharField(max_length=100, blank=True, default='')
    sync_result = models.JSONField(default=dict, blank=True)
    sync_error = models.TextField(blank=True, default='')
    credential_bound_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='testcase_sync_profiles_credential_bound',
    )
    credential_binding_fingerprint = models.CharField(max_length=64, blank=True, default='')
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='testcase_sync_profiles_created')
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    def credential_configuration_fingerprint(self):
        configuration = (
            self.project_id,
            self.provider,
            self.repository_url,
            self.api_base_url,
            self.token_env_ref,
            self.branch,
            self.path,
        )
        return hashlib.sha256(repr(configuration).encode('utf-8')).hexdigest()

    def has_valid_credential_binding(self):
        return bool(
            self.token_env_ref
            and self.credential_bound_by_id
            and self.credential_binding_fingerprint
            and self.credential_binding_fingerprint == self.credential_configuration_fingerprint()
        )

    class Meta:
        db_table = 'testcase_sync_profiles'
        ordering = ['project_id', 'name']
        constraints = [
            models.UniqueConstraint(fields=('project', 'name'), name='testcase_sync_profile_project_name_uniq'),
        ]


class TestCaseSourceBinding(models.Model):
    """Source metadata for one synchronized test case."""
    __test__ = False


    testcase = models.OneToOneField(TestCase, on_delete=models.CASCADE, related_name='source_binding')
    profile = models.ForeignKey(TestCaseSyncProfile, on_delete=models.CASCADE, related_name='bindings')
    external_ref = models.CharField(max_length=255)
    source_path = models.CharField(max_length=512)
    source_commit = models.CharField(max_length=128, blank=True, default='')
    source_hash = models.CharField(max_length=64, blank=True, default='')
    last_synced_at = models.DateTimeField(default=timezone.now)

    class Meta:
        db_table = 'testcase_source_bindings'
        constraints = [
            models.UniqueConstraint(fields=('profile', 'external_ref'), name='testcase_binding_profile_ref_uniq'),
        ]
        indexes = [models.Index(fields=('profile', 'source_path'), name='tc_binding_profile_path_idx')]
