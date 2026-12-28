from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0002_order_status_customer")]
    operations = [
        migrations.AddIndex(
            "order", models.Index(fields=["reference"], name="order_reference_idx")
        ),
    ]
