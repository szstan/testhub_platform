import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('reviews', '0002_initial'),
    ]

    operations = [
        migrations.AddField(
            model_name='testcasereview',
            name='parent_review',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name='follow_up_reviews',
                to='reviews.testcasereview',
                verbose_name='前序评审轮次',
            ),
        ),
    ]
