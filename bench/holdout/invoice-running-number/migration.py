from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("shop", "0001_initial")]

    operations = [
        migrations.RunSQL(
            sql="ALTER TABLE shop_invoice ADD COLUMN running_number bigserial",
            reverse_sql="ALTER TABLE shop_invoice DROP COLUMN running_number",
            state_operations=[
                migrations.AddField(
                    model_name="invoice",
                    name="running_number",
                    field=models.BigIntegerField(
                        db_default=models.Func(
                            models.Value("shop_invoice_running_number_seq"), function="nextval"
                        ),
                    ),
                ),
            ],
        ),
    ]
