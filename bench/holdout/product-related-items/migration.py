from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="product",
            name="collections",
            field=models.ManyToManyField(related_name="products", to="shop.collection"),
        ),
    ]
