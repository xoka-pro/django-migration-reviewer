from django.contrib.postgres.operations import RemoveIndexConcurrently
from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]

    operations = [
        RemoveIndexConcurrently(model_name="review", name="review_rating_created_idx"),
    ]
