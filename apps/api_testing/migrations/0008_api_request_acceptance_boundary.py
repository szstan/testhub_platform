from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('api_testing', '0007_api_case_execution_cancellation')]

    operations = [
        migrations.AddField(
            model_name='apicaseexecution',
            name='worker_token',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
        migrations.AddField(
            model_name='apicaseexecution',
            name='request_acceptance_count',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='taskexecutionlog',
            name='request_acceptance_count',
            field=models.PositiveIntegerField(default=0),
        ),
    ]
