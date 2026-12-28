from django.contrib.postgres.operations import AddConstraintNotValid
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]
    operations = [
        AddConstraintNotValid(
            "order",
            models.CheckConstraint(condition=models.Q(number__gte=0), name="order_number_gte_0"),
        ),
    ]
