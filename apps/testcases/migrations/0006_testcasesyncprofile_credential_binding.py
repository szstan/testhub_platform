from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ('testcases', '0005_testcasesyncprofile_sync_status'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='testcasesyncprofile',
            name='credential_bound_by',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='testcase_sync_profiles_credential_bound',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='testcasesyncprofile',
            name='credential_binding_fingerprint',
            field=models.CharField(blank=True, default='', max_length=64),
        ),
    ]
