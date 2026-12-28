from django.db import migrations, models


class Migration(migrations.Migration):
    atomic = False

    dependencies = [("shop", "0001_initial")]

    operations = [
        migrations.RunSQL(
            sql="CREATE UNIQUE INDEX CONCURRENTLY gift_card_code_uniq ON shop_giftcard (code)",
            reverse_sql="DROP INDEX CONCURRENTLY IF EXISTS gift_card_code_uniq",
        ),
        migrations.RunSQL(
            sql="""
                ALTER TABLE shop_giftcard
                    ADD CONSTRAINT gift_card_code_uniq UNIQUE USING INDEX gift_card_code_uniq
            """,
            reverse_sql="ALTER TABLE shop_giftcard DROP CONSTRAINT gift_card_code_uniq",
            state_operations=[
                migrations.AddConstraint(
                    model_name="giftcard",
                    constraint=models.UniqueConstraint(fields=["code"], name="gift_card_code_uniq"),
                ),
            ],
        ),
    ]
