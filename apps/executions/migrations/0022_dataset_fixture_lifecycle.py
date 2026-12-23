import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone


class Migration(migrations.Migration):
    dependencies = [
        ('executions', '0021_executionfailurereviewaudit'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='executiondataset',
            name='expires_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='executionfixture',
            name='status',
            field=models.CharField(choices=[
                ('created', 'Created'), ('cleaning', 'Cleaning'), ('cleaned', 'Cleaned'),
                ('skipped', 'Skipped'), ('failed', 'Failed'), ('confirmed', 'Confirmed by operator'),
            ], default='created', max_length=20),
        ),
        migrations.AddField(
            model_name='executionfixture',
            name='cleanup_confirmed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.CreateModel(
            name='ExecutionFixtureAudit',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('action', models.CharField(choices=[('prepared', 'Fixture prepared'), ('cleanup_confirmed', 'Cleanup confirmed by operator')], max_length=32)),
                ('references', models.JSONField(blank=True, default=dict)),
                ('note', models.TextField(blank=True, default='')),
                ('external_action_performed', models.BooleanField(default=False)),
                ('created_at', models.DateTimeField(default=timezone.now)),
                ('actor', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='execution_fixture_audits', to=settings.AUTH_USER_MODEL)),
                ('fixture', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='audits', to='executions.executionfixture')),
            ],
            options={
                'db_table': 'execution_fixture_audits',
                'ordering': ['-created_at', '-pk'],
            },
        ),
        migrations.AddConstraint(
            model_name='executionfixtureaudit',
            constraint=models.UniqueConstraint(fields=('fixture', 'action'), name='execution_fixture_audit_action_uniq'),
        ),
    ]
