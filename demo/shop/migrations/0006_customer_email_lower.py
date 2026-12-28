from django.contrib.postgres.operations import AddIndexConcurrently
from django.db import migrations, models
from django.db.models.functions import Lower


class Migration(migrations.Migration):
    atomic = False
    dependencies = [("shop", "0005_backfill_status")]
    operations = [
        AddIndexConcurrently("customer", models.Index(Lower("email"), name="customer_email_lower")),
        migrations.RunSQL("ANALYZE shop_customer"),
    ]
