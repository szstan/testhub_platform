import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('projects', '0002_initial'),
        ('requirement_analysis', '0007_analysistask_worker_lease_dispatch'),
        ('testcases', '0006_testcasesyncprofile_credential_binding'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='RequirementImpactDraft',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('before_document_id_snapshot', models.PositiveBigIntegerField()),
                ('after_document_id_snapshot', models.PositiveBigIntegerField()),
                ('before_document_title', models.CharField(max_length=200)),
                ('after_document_title', models.CharField(max_length=200)),
                ('before_text_sha256', models.CharField(max_length=64)),
                ('after_text_sha256', models.CharField(max_length=64)),
                ('evidence', models.JSONField(default=dict)),
                ('created_by_name', models.CharField(blank=True, default='', max_length=150)),
                ('status', models.CharField(choices=[('pending', '待审批'), ('approved', '已批准'), ('rejected', '已驳回')], default='pending', max_length=16)),
                ('decided_by_name', models.CharField(blank=True, default='', max_length=150)),
                ('decision_reason', models.TextField(blank=True, default='')),
                ('decided_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('after_document', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='impact_drafts_after', to='requirement_analysis.requirementdocument')),
                ('before_document', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='impact_drafts_before', to='requirement_analysis.requirementdocument')),
                ('created_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='requirement_impact_drafts_created', to=settings.AUTH_USER_MODEL)),
                ('decided_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='requirement_impact_drafts_decided', to=settings.AUTH_USER_MODEL)),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='requirement_impact_drafts', to='projects.project')),
            ],
            options={
                'db_table': 'requirement_impact_drafts',
                'ordering': ['-created_at', '-id'],
                'indexes': [models.Index(fields=['project', 'status', '-created_at'], name='req_impact_proj_status_idx')],
            },
        ),
        migrations.CreateModel(
            name='GeneratedCaseAdoption',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('generated_case_id', models.CharField(max_length=100)),
                ('saved_test_case_pk', models.PositiveBigIntegerField()),
                ('last_project_id', models.PositiveBigIntegerField(blank=True, null=True)),
                ('adopted_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('deleted_at', models.DateTimeField(blank=True, null=True)),
                ('generation_task', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='adoption_traces', to='requirement_analysis.testcasegenerationtask')),
                ('test_case', models.OneToOneField(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='generation_adoption_trace', to='testcases.testcase')),
            ],
            options={
                'db_table': 'requirement_generated_case_adoptions',
                'ordering': ['generation_task_id', 'id'],
                'indexes': [models.Index(fields=['generation_task', 'adopted_at'], name='req_gen_adopt_task_idx')],
                'constraints': [models.UniqueConstraint(fields=('generation_task', 'generated_case_id'), name='req_gen_adopt_case_uniq')],
            },
        ),
        migrations.CreateModel(
            name='GeneratedCaseLifecycleEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('event_type', models.CharField(choices=[('modified', '用例已修改'), ('deleted', '用例已删除'), ('defect_linked', '关联缺陷'), ('defect_unlinked', '解除缺陷关联')], max_length=24)),
                ('occurred_at', models.DateTimeField(default=django.utils.timezone.now)),
                ('changed_fields', models.JSONField(blank=True, default=list)),
                ('evidence', models.JSONField(blank=True, default=dict)),
                ('adoption', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='events', to='requirement_analysis.generatedcaseadoption')),
            ],
            options={
                'db_table': 'requirement_generated_case_lifecycle_events',
                'ordering': ['occurred_at', 'id'],
                'indexes': [models.Index(fields=['adoption', 'occurred_at'], name='req_gen_event_adopt_idx')],
            },
        ),
    ]
