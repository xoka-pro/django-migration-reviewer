from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]

    operations = [
        migrations.RemoveField(model_name="product", name="labels"),
        migrations.AlterField(
            model_name="product",
            name="summary",
            field=models.CharField(max_length=300),
        ),
    ]
