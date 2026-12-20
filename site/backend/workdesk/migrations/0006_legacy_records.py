from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("workdesk", "0005_ticket_preferences")]
    operations = [
        migrations.AddField(model_name="store", name="import_rolled_back", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="stockrecord", name="import_rolled_back", field=models.BooleanField(default=False)),
        migrations.AddField(
            model_name="stockrecord", name="legacy_key",
            field=models.CharField(blank=True, max_length=80, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="repair", name="legacy_key",
            field=models.CharField(blank=True, max_length=80, null=True, unique=True),
        ),
    ]
