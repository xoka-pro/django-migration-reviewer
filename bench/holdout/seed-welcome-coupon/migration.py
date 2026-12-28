from django.db import migrations


def create_welcome_coupon(apps, schema_editor):
    from shop.models import Coupon

    Coupon.objects.get_or_create(code="WELCOME10", defaults={"percent_off": 10})


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]

    operations = [
        migrations.RunPython(create_welcome_coupon),
    ]
