import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('executions', '0020_testruncasehistory_snapshot_fields'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='ExecutionFailureReviewAudit',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('action', models.CharField(choices=[('created', 'Created'), ('updated', 'Updated')], max_length=16)),
                ('previous_category', models.CharField(blank=True, default='', max_length=32)),
                ('category', models.CharField(choices=[('PRODUCT', 'Product'), ('TEST', 'Test'), ('ENVIRONMENT', 'Environment'), ('INFRASTRUCTURE', 'Infrastructure'), ('DATA', 'Data'), ('PERFORMANCE', 'Performance'), ('TIMEOUT', 'Timeout'), ('UNKNOWN', 'Unknown')], max_length=32)),
                ('note', models.TextField(blank=True, default='')),
                ('metadata', models.JSONField(blank=True, default=dict)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('actor', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='execution_failure_review_audits', to=settings.AUTH_USER_MODEL)),
                ('ai_suggestion', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='failure_review_audits', to='executions.executionaisuggestion')),
                ('review', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='audit_entries', to='executions.executionfailurereview')),
            ],
            options={
                'db_table': 'execution_failure_review_audits',
                'ordering': ['-created_at', '-pk'],
            },
        ),
        migrations.AddIndex(
            model_name='executionfailurereviewaudit',
            index=models.Index(fields=['review', '-created_at'], name='exec_fail_rev_audit_idx'),
        ),
    ]
