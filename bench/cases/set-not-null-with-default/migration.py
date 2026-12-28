from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]
    operations = [
        migrations.AlterField(
            "order", "note", models.CharField(default="", max_length=200), preserve_default=False
        ),
    ]
