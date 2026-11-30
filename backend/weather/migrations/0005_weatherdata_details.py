from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("weather", "0004_trackedcity_coordinates"),
    ]

    operations = [
        # Offline por diseño (decisión L5): sólo columnas anulables; los valores
        # reales los completa el comando backfill_weather_details.
        migrations.AddField(
            model_name="weatherdata",
            name="feels_like",
            field=models.DecimalField(
                blank=True, decimal_places=2, max_digits=5, null=True
            ),
        ),
        migrations.AddField(
            model_name="weatherdata",
            name="pressure",
            field=models.DecimalField(
                blank=True, decimal_places=2, max_digits=7, null=True
            ),
        ),
        migrations.AddField(
            model_name="weatherdata",
            name="condition",
            field=models.CharField(blank=True, max_length=40, null=True),
        ),
    ]
