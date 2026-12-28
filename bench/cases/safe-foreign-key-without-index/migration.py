from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]
    operations = [
        migrations.AddField(
            "order",
            "customer",
            models.ForeignKey("shop.customer", models.CASCADE, db_index=False, null=True),
        ),
    ]
