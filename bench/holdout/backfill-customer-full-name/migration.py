from django.db import migrations, models


def fill_full_name(apps, schema_editor):
    Customer = apps.get_model("shop", "Customer")
    for customer in Customer.objects.iterator(chunk_size=2000):
        customer.full_name = f"{customer.first_name} {customer.last_name}".strip()
        customer.save(update_fields=["full_name"])


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="customer",
            name="full_name",
            field=models.CharField(max_length=161, null=True),
        ),
        migrations.RunPython(fill_full_name, migrations.RunPython.noop),
    ]
