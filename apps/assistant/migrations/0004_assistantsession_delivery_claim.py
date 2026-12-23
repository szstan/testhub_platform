from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('assistant', '0003_chatmessage_delivery_error_and_more')]

    operations = [
        migrations.AddField(
            model_name='assistantsession', name='send_claim_id',
            field=models.CharField(max_length=32, blank=True, default='', editable=False),
        ),
        migrations.AddField(
            model_name='assistantsession', name='send_claim_expires_at',
            field=models.DateTimeField(null=True, blank=True, editable=False),
        ),
    ]
