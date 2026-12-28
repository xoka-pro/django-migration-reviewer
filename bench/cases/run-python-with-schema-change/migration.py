from django.db import migrations, models


def fill_note(apps, schema_editor):
    Order = apps.get_model("shop", "Order")
    last = 0
    while ids := list(
        Order.objects.filter(pk__gt=last).order_by("pk").values_list("pk", flat=True)[:1000]
    ):
        Order.objects.filter(pk__in=ids, note=None).update(note="")
        last = ids[-1]


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]
    operations = [
        migrations.AddField("order", "archived", models.BooleanField(null=True)),
        migrations.RunPython(fill_note, migrations.RunPython.noop),
    ]
