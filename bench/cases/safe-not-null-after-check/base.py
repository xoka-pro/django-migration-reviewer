from django.contrib.postgres.operations import AddConstraintNotValid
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
            ],
        ),
        AddConstraintNotValid(
            "order",
            models.CheckConstraint(
                condition=models.Q(note__isnull=False), name="order_note_not_null"
            ),
        ),
    ]
