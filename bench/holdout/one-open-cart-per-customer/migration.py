from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunSQL(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS cart_one_open_per_customer
                        ON shop_cart (customer_id)
                        WHERE status = 'open'
                    """
                ),
            ],
            state_operations=[
                migrations.AddConstraint(
                    model_name="cart",
                    constraint=models.UniqueConstraint(
                        fields=["customer_id"],
                        condition=models.Q(status="open"),
                        name="cart_one_open_per_customer",
                    ),
                ),
            ],
        ),
    ]
