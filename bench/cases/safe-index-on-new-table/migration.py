from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="Refund",
            fields=[
                ("id", models.BigAutoField(primary_key=True)),
                ("reason", models.CharField(max_length=100)),
            ],
        ),
        migrations.AddIndex("refund", models.Index(fields=["reason"], name="refund_reason_idx")),
    ]
