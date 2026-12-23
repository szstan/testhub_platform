"""Allow imported CI runs in quality-intelligence source scopes."""

from django.db import migrations, models


_SOURCE_CHOICES = [
    ("API", "API"),
    ("UI", "UI"),
    ("APP", "APP"),
    ("PERF", "Performance"),
    ("CI", "CI job"),
]


class Migration(migrations.Migration):
    dependencies = [("quality_intelligence", "0007_project_namespaces_and_cluster_index")]

    operations = [
        migrations.AlterField(
            model_name="qualityrun",
            name="source_type",
            field=models.CharField(choices=_SOURCE_CHOICES, max_length=16),
        ),
        migrations.AlterField(
            model_name="qualitytestprofile",
            name="source_type",
            field=models.CharField(choices=_SOURCE_CHOICES, max_length=16),
        ),
        migrations.AlterField(
            model_name="qualitybaseline",
            name="source_type",
            field=models.CharField(choices=_SOURCE_CHOICES, max_length=16),
        ),
    ]
