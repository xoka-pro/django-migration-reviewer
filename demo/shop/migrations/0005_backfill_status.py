from django.db import migrations


def fill_status(apps, schema_editor):
    Order = apps.get_model("shop", "Order")
    for order in Order.objects.all():
        order.status = "paid" if order.total else "new"
        order.save()


class Migration(migrations.Migration):
    dependencies = [("shop", "0004_order_total_bigint")]
    operations = [migrations.RunPython(fill_status)]
