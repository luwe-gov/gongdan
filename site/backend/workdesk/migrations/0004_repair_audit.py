import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("workdesk", "0003_service_defaults")]
    operations = [
        migrations.AddField(model_name="repair", name="voided", field=models.BooleanField(default=False)),
        migrations.AddField(
            model_name="stockrecord", name="repair",
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, to="workdesk.repair"),
        ),
        migrations.AddField(
            model_name="stockrecord", name="repair_snapshot", field=models.JSONField(blank=True, default=dict),
        ),
    ]
