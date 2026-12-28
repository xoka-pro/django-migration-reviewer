from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0003_order_reference_index")]
    operations = [
        migrations.AlterField("order", "total", models.BigIntegerField()),
    ]
