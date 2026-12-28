import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]
    operations = [
        migrations.AddField("order", "status", models.CharField(default="new", max_length=20)),
        migrations.AddField(
            "order",
            "customer",
            models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.CASCADE, to="shop.customer"
            ),
        ),
    ]
