from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(
            name="Customer",
            fields=[
                ("id", models.BigAutoField(primary_key=True)),
                ("email", models.CharField(max_length=200)),
            ],
        ),
        migrations.CreateModel(
            name="Order",
            fields=[
                ("id", models.BigAutoField(primary_key=True)),
                ("reference", models.CharField(max_length=100)),
                ("number", models.IntegerField()),
                ("note", models.CharField(max_length=200, null=True)),
                (
                    "customer",
                    models.ForeignKey(
                        "shop.customer", models.CASCADE, db_constraint=False, null=True
                    ),
                ),
            ],
        ),
    ]
