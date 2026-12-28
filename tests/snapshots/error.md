## migrev: 1 migration could not be analysed

These files were **not** checked, so the result below is incomplete:

- `shop/migrations/0004_c.py`: ValueError: boom

### `shop.0002_a`

**BLOCK L001** Index on shop\_order is built without CONCURRENTLY  
`shop/migrations/0002_a.py:1`

Every INSERT, UPDATE and DELETE on the table waits until the build ends. Lock: `SHARE`. [Documentation](https://www.postgresql.org/docs/17/sql-createindex.html)

<details><summary>Safe way</summary>

```python
# In a migration of its own. If the index comes from db_index or a ForeignKey,
# set db_index=False there and declare the index in Meta.indexes.
from django.contrib.postgres.operations import AddIndexConcurrently

class Migration(migrations.Migration):
    atomic = False
    operations = [AddIndexConcurrently(model_name, index)]
```

</details>

1 migration checked.
