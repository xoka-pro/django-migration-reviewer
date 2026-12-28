from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]

    operations = [
        migrations.AlterField(
            model_name="orderline",
            name="price",
            field=models.DecimalField(db_column="unit_price", decimal_places=4, max_digits=12),
        ),
    ]
