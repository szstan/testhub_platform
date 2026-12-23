from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('ui_automation', '0009_workbench_worker_lease'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='testscript',
            name='revision',
            field=models.PositiveIntegerField(default=1, editable=False, verbose_name='修订号'),
        ),
        migrations.CreateModel(
            name='TestScriptRevision',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('revision', models.PositiveIntegerField()),
                ('action', models.CharField(choices=[('create', '创建'), ('edit', '编辑'), ('rollback', '回滚')], default='edit', max_length=20)),
                ('before_snapshot', models.JSONField(default=dict, editable=False)),
                ('after_snapshot', models.JSONField(default=dict, editable=False)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('changed_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='ui_test_script_revisions', to=settings.AUTH_USER_MODEL)),
                ('project', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='script_revisions', to='ui_automation.uiproject')),
                ('script', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='revisions', to='ui_automation.testscript')),
            ],
            options={
                'db_table': 'ui_test_script_revisions',
                'ordering': ['-revision'],
                'constraints': [models.UniqueConstraint(fields=('script', 'revision'), name='ui_script_revision_uniq')],
                'indexes': [models.Index(fields=['project', 'script', '-revision'], name='ui_script_rev_scope_idx')],
            },
        ),
    ]
