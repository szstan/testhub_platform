from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('api_testing', '0006_api_case_execution_heartbeat')]

    operations = [
        migrations.AddField(
            model_name='apicaseexecution',
            name='cancel_requested',
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name='apicaseexecution',
            name='status',
            field=models.CharField(
                choices=[
                    ('PENDING', '待执行'), ('RUNNING', '执行中'),
                    ('COMPLETED', '已完成'), ('FAILED', '失败'), ('CANCELLED', '已取消'),
                ],
                default='PENDING',
                max_length=20,
            ),
        ),
    ]
