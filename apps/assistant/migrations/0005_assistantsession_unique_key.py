from django.db import migrations, models
from django.db.models import Count


def check_legacy_duplicates(apps, schema_editor):
    session = apps.get_model('assistant', 'AssistantSession')
    duplicates = session.objects.using(schema_editor.connection.alias).values('user_id', 'session_id').annotate(
        total=Count('pk'),
    ).filter(total__gt=1)
    if duplicates.exists():
        # Never merge or delete conversations automatically: upstream pointers
        # and messages may differ. An operator must resolve these before retry.
        raise RuntimeError('Duplicate assistant session keys found; reconcile conversation history before migration')


class Migration(migrations.Migration):
    dependencies = [('assistant', '0004_assistantsession_delivery_claim')]

    operations = [
        migrations.RunPython(check_legacy_duplicates, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name='assistantsession',
            constraint=models.UniqueConstraint(fields=('user', 'session_id'), name='assistant_session_user_key_uniq'),
        ),
    ]
