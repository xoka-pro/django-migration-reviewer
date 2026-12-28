from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = []

    operations = [
        migrations.CreateModel(
            name="Invoice",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("customer_email", models.EmailField(max_length=254)),
                ("issued_at", models.DateTimeField()),
            ],
        ),
    ]
