from django.db import migrations

BATCH_SIZE = 1000


def set_default_channel(apps, schema_editor):
    Order = apps.get_model("shop", "Order")
    last_pk = 0
    while True:
        pks = list(
            Order.objects.filter(pk__gt=last_pk)
            .order_by("pk")
            .values_list("pk", flat=True)[:BATCH_SIZE]
        )
        if not pks:
            break
        Order.objects.filter(pk__in=pks, channel__isnull=True).update(channel="web")
        last_pk = pks[-1]


class Migration(migrations.Migration):
    atomic = False

    dependencies = [("shop", "0001_initial")]

    operations = [
        migrations.RunPython(set_default_channel, migrations.RunPython.noop),
    ]
