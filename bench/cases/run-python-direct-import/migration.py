from django.db import migrations
from shop.models import Customer


def create_customer(apps, schema_editor):
    Customer.objects.get_or_create(email="system@example.com")


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]
    operations = [
        migrations.RunPython(create_customer, migrations.RunPython.noop),
    ]
