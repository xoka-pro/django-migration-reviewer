## migrev: 1 blocking problem, 2 warnings, 1 note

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

**WARN L005** CHECK on shop\_order scans the table under an exclusive lock  
`shop/migrations/0002_a.py:2`

Reads and writes wait until Postgres has checked every existing row. Lock: `ACCESS EXCLUSIVE`. [Documentation](https://www.postgresql.org/docs/17/sql-altertable.html)

<details><summary>Safe way</summary>

```python
from django.contrib.postgres.operations import AddConstraintNotValid, ValidateConstraint

# Migration 1:
AddConstraintNotValid(model_name, constraint)
# Migration 2, separate so that the lock from migration 1 is released first:
ValidateConstraint(model_name, constraint_name)
```

</details>

**WARN L007** 2 slow operations share one transaction  
`shop/migrations/0002_a.py:2`

Locks are released only at commit, so the tables stay blocked for the sum of all these operations. [Documentation](https://www.postgresql.org/docs/17/explicit-locking.html)

<details><summary>Safe way</summary>

```python
# Put each of these operations in a migration of its own.
```

</details>

**INFO unparsed** Statement not analysed: TRUNCATE shop\_order  
`shop/migrations/0002_a.py:3`

No rule covers this statement, so its effect was not checked. [Documentation](https://www.postgresql.org/docs/17/)

<details><summary>Safe way</summary>

```python
# Review this statement by hand.
```

</details>

<details><summary>1 finding suppressed in the code</summary>

- L001 `shop/migrations/0003_b.py:1` Index on shop\_order is built without CONCURRENTLY. Reason: ten rows

</details>

2 migrations checked.
