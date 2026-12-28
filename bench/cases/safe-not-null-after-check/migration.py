from django.contrib.postgres.operations import ValidateConstraint
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]
    operations = [
        ValidateConstraint("order", "order_note_not_null"),
        migrations.AlterField("order", "note", models.CharField(max_length=200)),
    ]
