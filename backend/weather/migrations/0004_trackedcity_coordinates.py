from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("weather", "0003_cleanup_indexes_and_ordering"),
    ]

    operations = [
        migrations.AddField(
            model_name="trackedcity",
            name="latitude",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="trackedcity",
            name="longitude",
            field=models.FloatField(blank=True, null=True),
        ),
    ]
